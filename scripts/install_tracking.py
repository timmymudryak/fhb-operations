"""Install change tracking for the currently configured Mac user."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from layout import ROOT,STATE,load_config

cfg=load_config()
service="com.fasthomebuyer.operations-history"
path=Path.home()/"Library/LaunchAgents"/(service+".plist")
path.parent.mkdir(parents=True,exist_ok=True);STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
settings={"Label":service,"ProgramArguments":[sys.executable,"-B",str(ROOT/"scripts/watch.py")],
          "RunAtLoad":True,"StartInterval":600,"ProcessType":"Background","WorkingDirectory":str(ROOT),
          "EnvironmentVariables":{"PATH":str(Path.home()/".local/bin")+":/usr/bin:/bin:/usr/sbin:/sbin","GIT_TERMINAL_PROMPT":"0","GH_PROMPT_DISABLED":"1"},
          "StandardOutPath":str(STATE/"sync.log"),"StandardErrorPath":str(STATE/"sync-errors.log")}
path.write_bytes(plistlib.dumps(settings));domain="gui/"+str(os.getuid())
existing=subprocess.run(["launchctl","print",domain+"/"+service],capture_output=True)
if existing.returncode==0:subprocess.run(["launchctl","bootout",domain+"/"+service],check=True)
subprocess.run(["launchctl","bootstrap",domain,str(path)],check=True)
print("GitHub tracking is installed for this Mac login.")
