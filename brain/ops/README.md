# Private Oracle knowledge database

Use a dedicated first installation on Oracle Linux 9 x86_64. The package route targets Enterprise Linux 9 compatible RPMs. PostgreSQL's [Red Hat family download guidance](https://www.postgresql.org/download/linux/redhat/) lists supported upstream platforms. The initial deployment verified Oracle Linux 9.8 x86_64, PostgreSQL 16.16, pgvector 0.8.7 and Python 3.12.16 on the target. Check the actual versions again before a replacement installation. The [official PGDG repository](https://download.postgresql.org/pub/repos/yum/16/redhat/rhel-9-x86_64/) distributes PostgreSQL 16 and the [matching vector extension](https://github.com/pgvector/pgvector#yum). The script checks signed metadata and packages and scopes the extra repository to this one installation. A temporary development wheel is unsuitable for the production server.

## First installation

1. Stage this reviewed directory as `/opt/fhb-brain/ops` with `/opt/fhb-brain/schema.sql` from the same release. Keep root ownership throughout and refuse writable ancestors. The Python service uses its own `/opt/fhb-brain/venv`. Database bootstrap does not modify that environment.
2. Check host load and memory when other scheduled jobs are idle. Check at least 2 GiB free before and after package installation, 128 MiB available RAM and about 4 GiB configured swap with at least 1 GiB free. The check refuses existing server packages, ordinary data paths, service names, active PostgreSQL processes and conflicting identities. Inspect any nonstandard or dormant clusters separately. Never point these scripts at another service’s database.
3. Run the read-only check first. Only the explicit install mode modifies the system.

```sh
sudo bash /opt/fhb-brain/ops/install-db.sh check
sudo bash /opt/fhb-brain/ops/install-db.sh install
sudo systemctl is-active fhb-brain-db.service
```

The fresh install verifies the [RHEL PGDG key](https://download.postgresql.org/pub/repos/yum/keys/) against the reviewed SHA-256 pin. It imports that public RPM key, downloads from PGDG 16, OL9 BaseOS and AppStream, refuses dependency upgrades and tests the RPM transaction first. If key rotation, SELinux tooling, repositories or dependencies stop installation, resolve that exact dependency. Keep signature verification and SELinux enabled. A partial setup deliberately blocks a second installation. Preserve the database and inspect the incomplete step before resuming. There is no forced reset.

The DB listens only on `/run/fhb-brain-db`, never a public or loopback TCP socket. It uses peer authentication. The system user `fhbpg` owns only the dedicated cluster in `/var/lib/fhb-brain-db/data`. The no-login-shell service accounts `fhbread` and `fhbingest` authenticate as themselves. Their primary groups are private and both have access to the socket group `fhbbrdb`. The root-owned systemd environment files are `/etc/fhb/brain-reader.env` and `/etc/fhb/brain-writer.env`. They contain local routing information only. Services requiring the database should use `After=` and `Requires=fhb-brain-db.service`. Do not make the existing n8n scheduler depend on this new service.

PostgreSQL starts with 24 MiB shared buffers, 1 MiB work memory, 12 connection slots, no JIT and no parallel query workers. The unit has a 160 MiB soft and 224 MiB hard limit. The reader is limited to four connections and the writer to two. Do not enable the application until a representative ingest, concurrent read and a real backup fit alongside the scheduled jobs. Review OL9 security updates and the current PGDG minor release before applying new packages in a separate maintenance window. The PGDG repository is deliberately temporary.

## Recovery

Stage the independent repository recovery recipient from the reviewed repository at `/opt/fhb-brain/ops/recovery-recipient.txt` as root, non-writable to others. The other public recipient is the existing Oracle host recovery recipient under `/opt/fhb/ppc-calibration`. The tool needs the corresponding local age identity and the existing age executable. Do not print, copy into the repository or embed the identity in a service file.

```sh
sudo bash /opt/fhb-brain/ops/archive-db.sh backup
sudo bash /opt/fhb-brain/ops/archive-db.sh drill "$absolute_archive_path" "$trusted_ciphertext_sha256"
sudo bash /opt/fhb-brain/ops/archive-db.sh shadow "$absolute_archive_path" "$trusted_ciphertext_sha256"
```

Each backup takes a single consistent PostgreSQL binary COPY of the append-only source receipts and encrypts the stream for both recipients. It restores into a new private scratch database and checks revision continuity, lead scope, namespace and reconstructed latest pointers before publishing the archive under `/var/backups/fhb-brain`. Empty restores fail. The script prints a ciphertext digest and path. Store the digest through an independently trusted channel. Only ciphertext may enter the existing private recovery flow. This tool does not schedule backups, upload files or rotate archives. A copy on the same host is insufficient for disaster recovery. Verify the off-host digest, re-download and perform a real drill before relying on it.

Use matching PostgreSQL major, pgvector binary format and schema for recovery. The drill removes its own disposable database. The shadow option leaves a newly named isolated database with no application access for operator review. Neither overwrites the active database. Compare known record counts, versions, a held item and a negative cross-lead query before a separately approved switchover. Restore the signed source release and approved event files too. The index by itself does not include those originals.

## Rollback

Stop only the new application services and disable only their clock. For the dedicated database use `sudo systemctl disable --now fhb-brain-db.service`. Preserve its data, receipts, logs and encrypted copies. A subsequent `enable --now` can resume the same intact cluster. Do not run initdb again. For rollback to a prior application version, keep the database stopped until schema compatibility is checked. Existing FHB jobs, account grants, PostgreSQL installations and other protected services must be left alone. An uninstall, production database replacement or removal of backups requires its own review.
