# FHB onboarding trial

Open **Open n8n.command** to use the local n8n editor. Its onboarding workflow is already imported. Select **Execute workflow**, then open **Draft onboarding tasks** to see five rows and the missing trainer. The example uses fictional people. Each date counts weekdays.

Open **Open GitHub Copilot.command** to change the sample workflow and its matching notes. Open **Open playbook with Copilot.command** to work in the actual Obsidian vault. GitHub sign-in enables Copilot responses. Obsidian’s Markdown and Bases skills are installed for Copilot.

The local Git repository records changes to the sample project. The source file for import into another n8n workspace is **Team Onboarding.n8n.json**. If Copilot changes it, import the revised file into the intended test workflow. Run `node --test onboarding.test.cjs` to verify the sample before import.
