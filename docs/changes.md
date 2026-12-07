# Track or undo a change

On the Oracle installation, edit a playbook in the private GitHub vault or save a workflow in the private n8n editor. Oracle checks both each hour. See the [cloud editing and recovery guide](../deployment/oracle/cloud-editors.md). Every saved workflow in the dedicated FHB n8n instance is identified by its stable ID. The deployment register records which definitions were published, active or archived and any credential types that need rebinding on a new installation. A published definition that differs from the working draft is preserved separately. The [commit list](https://github.com/timmymudryak/fhb-operations/commits/main) shows when GitHub received the change, which files changed and the exact line differences. The timestamp is the capture time.

**Review a proposed change.** Create a branch on GitHub, edit the note or workflow definition, and open a pull request. Include the process rule, affected operations, source of the change, and an example of the expected result. GitHub runs a fresh n8n import, checks the workflow graphs, and executes the fictional handoff and onboarding tests.

**Edit from another computer.** Save an approved playbook edit on GitHub’s main branch. At the next capture it appears in the live vault, with links restored for the live installation. A GitHub deletion of an unchanged tracked note preserves a recovery copy. A note edited independently in both places requires reconciliation. Program and workflow changes on GitHub require deployment review.

**If GitHub and the live desk diverge.** The capture job stops before replacing either version. Review the incoming diff and the live version. To use a remote workflow, restore it into an empty test system first. Apply the approved change in the live editor and save. Fast-forward the checkout to the agreed commit when its working tree is clean. The next capture compares the app and repository to the last recorded baseline. The log in FHB GitHub shows the files when both changed.

**Recover an older version.** On GitHub open a file, choose History, and select the last good revision. Use a new branch or a revert commit to record the correction. For a fresh restoration, select that revision before running the recovery instructions. Earlier versions remain in Git history.

**Source refresh.** Playbook and native workflow changes are captured automatically. The Nucleus comparison and chat interpretation are dated research. A new source review updates the evidence table, the playbook rule and its verification date together.
