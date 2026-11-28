"""Place verified inputs into a freshly restored system and keep its source links usable."""
import json
from pathlib import Path
import sys
import shutil
from html import escape
from backup import verify

def activate(source,dest):
    verify(source)
    cfg={k:Path(v) for k,v in json.loads((dest/"machine.json").read_text()).items()}
    sentinel=cfg["runtime"]/"operations/sources/leo.json"
    if sentinel.exists():raise ValueError("Choose a fresh restore to preserve existing source records.")
    for incoming,out in [("foundation",cfg["foundation"]),("exchange",cfg["exchange"]),("runtime",cfg["runtime"]/"operations"),("vault",cfg["vault"])]:
        shutil.copytree(source/incoming,out,dirs_exist_ok=True)
    # Keep the verified source package intact. Relocate only the installed working copies.
    source_urls=set()
    packets=cfg["exchange"]/"input"
    foundation_url=(cfg["foundation"]/"Start Here.html").as_uri()
    for path in packets.glob("*.json"):
        packet=json.loads(path.read_text())
        if isinstance(packet.get("foundation"),str) and packet["foundation"].startswith("file:"):
            source_urls.add(packet["foundation"])
            packet["foundation"]=foundation_url
            path.write_text(json.dumps(packet,ensure_ascii=False,indent=2)+"\n")
    reports=cfg["vault"]/"FHB Operations/Reports"
    for path in reports.glob("*.md"):
        previous=path.read_text();updated=previous
        for url in source_urls:updated=updated.replace(url,foundation_url)
        if previous!=updated:path.write_text(updated)
    mapping={"Overdue Task Review.html":"Task ownership and deadlines","Signed Deal Review.html":"Signed deal handoff report"}
    for target,title in mapping.items():
        (cfg["foundation"]/target).write_text("<meta charset=utf-8><pre>"+escape((reports/(title+".md")).read_text())+"</pre>")
    links="".join('<li><a href="'+f.name+'">'+escape(f.stem)+'</a></li>' for f in cfg["foundation"].glob("*.html"))
    (cfg["foundation"]/"Start Here.html").write_text("<meta charset=utf-8><h1>Recovered operations reports</h1><ul>"+links+"</ul><p>The original accounting and CRM source systems retain the underlying evidence.</p>")
    print("Restored the verified report inputs into",dest)

if __name__=="__main__":activate(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
