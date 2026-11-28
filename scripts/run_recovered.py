"""Run the operations desk from a recovered system's own configuration."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from restore import environment

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--system",type=Path,required=True)
    ap.add_argument("action",choices=["desk","handoffs","ai","new-handoff","serve-ai"])
    ap.add_argument("--saved",action="store_true",help="Use the dated recovered Leo source")
    args=ap.parse_args()
    cfg={k:Path(v) for k,v in json.loads((args.system/"machine.json").read_text()).items()}
    command=[sys.executable,"-B",str(cfg["studio"]/"engine/run.py"),args.action]
    if args.saved:command.append("--saved")
    subprocess.run(command,env=environment(cfg),check=True)
if __name__=="__main__":main()
