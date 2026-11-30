# Run Nucleus on a team host

The private release contains the app, its database, role assignments, reports and recording library. A Linux host can serve that release continuously using Node 24, systemd and nginx. Each person signs in with their own joined profile. The operations Mac and the existing Base44 domain can remain available during acceptance.

## Prepare the host

1. Select the staging hostname and a machine with persistent storage. Obtain the TLS certificate and key for that name. Allow the team’s intended route to HTTPS. Node listens only on the machine’s loopback interface. Keep the recovery identity outside the application account.
2. Install Node 24 in a system-wide location, nginx with TLS support, Python 3, OpenSSL and the GitHub CLI. Create a system account and group named `fhb-nucleus`. Clone the private repository with an authorized operator account.
3. Follow the [new-computer recovery steps](nucleus.md#on-a-replacement-computer) to restore the chosen release to a new private directory. Put the complete recovered folder at `/var/lib/fhb-nucleus/system`, owned by `fhb-nucleus:fhb-nucleus`, readable only by that account and system administrators. Keep `/var/lib/fhb-nucleus` under administrator control. The service writes its application database, recordings and working files under the system folder.
4. Generate the two configuration files below. Supply the selected hostname, installed Node executable, certificate chain and key. The output directory must be new. For a rehearsal restricted to the host itself, add `--loopback`.

```sh
python3 nucleus/team_host.py --host "$FHB_TEAM_HOST" --node "$(command -v node)" \
  --certificate "$FHB_TLS_CHAIN" --key "$FHB_TLS_KEY" --output "$FHB_NEW_CONFIG"
```

5. Install `fhb-nucleus.service` from that directory into `/etc/systemd/system/`. Install `fhb-nucleus.conf` inside the nginx HTTP configuration’s active site directory. Run `systemd-analyze verify /etc/systemd/system/fhb-nucleus.service` and `nginx -t`. Reload systemd, enable and start `fhb-nucleus.service`, then reload nginx. The service restarts after a failure or reboot. An administrator should monitor certificate renewal, service health and backup age on the selected host. [systemd service options](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) · [nginx HTTPS](https://nginx.org/en/docs/http/ngx_http_ssl_module.html) · [nginx proxy configuration](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

## Bind sign-in and verify access

An administrator can first open a single joined profile using a five-minute individual link. Run `nucleus/manage.py issue` on the host as the service account with `--system /var/lib/fhb-nucleus/system`, `--email` set to the specific joined account and `FHB_NUCLEUS_ORIGIN` set to the selected HTTPS origin. Treat the printed link as a temporary credential.

For Google sign-in, authorize the exact callback `https://<team-host>/auth/google/callback` on the chosen Google OAuth client. Keep `FHB_NUCLEUS_GOOGLE_CLIENT_ID` and `FHB_NUCLEUS_GOOGLE_CLIENT_SECRET` in the administrator-owned, mode-0600 `/etc/fhb-nucleus/connections.env`. Restart the service after updating it. Confirm an actual joined member can complete Google sign-in and reach their own application profile. Invitation-only records require a separate enrollment decision.

On staging, check the signed-deal report and batch time as an administrator, a rep’s assigned training and recording playback as that rep, and the rep’s restricted access to reconciliation. Restart the service, confirm the same report and identity, then sign out. The [hosted recovery check](../.github/workflows/nucleus-recovery.yml) runs the generated service and nginx on a private loopback listener with a temporary certificate and no production credentials. It checks the Google authorization redirect. Account-provider consent and live credentials are verified on the selected team host.

## Before moving production

The restored signed-deal desk initially shows the saved report and its original Leo capture time. Bind the authorized Leo and n8n runner, enable the new host’s encrypted checkpoints, and verify a fresh capture and recovery from that host. The service’s default writable directory is its restored system folder. If the operations workspace uses other locations, give the service the required read and write access to those specific folders. Rehearse approved Drive, Slack and Ads connections individually with the relevant operating owner. Compare the latest Base44 exports and joined roster again.

Move the domain and scheduled writers after the owner selects the cutover. If an issue appears after production writes begin, retain the new host’s records and reconcile them before returning writers to the original. Keep both recovery checkpoints and the former service accessible during that comparison.
