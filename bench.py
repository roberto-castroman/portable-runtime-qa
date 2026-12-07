"""One fixed synthetic workload, executed once at container startup. No real data."""
import contextlib, json, os, pathlib, shutil, sqlite3, subprocess, tempfile, time

def cgroup_read(*names):
    for name in names:
        try:
            s = pathlib.Path(name).read_text().strip()
            return int(s) if s.isdigit() else None
        except (OSError, ValueError): pass
    return None

def memory():
    return {
        "current_bytes": cgroup_read("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
        "peak_bytes": cgroup_read("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"),
        "limit_bytes": cgroup_read("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    }

def run(artifacts=None):
    result = {"fixture":"12-page synthetic report; 5000 SQLite rows; Node process holding 24 MiB", "sqlite_ok":False, "node_ok":False, "pdf_ok":False, "memory_before":memory()}
    start=time.monotonic()
    child=None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        root=pathlib.Path(d)
        try:
            t=time.monotonic()
            with contextlib.closing(sqlite3.connect(root/"fixture.sqlite")) as db:
                db.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY, price INTEGER)")
                db.executemany("INSERT INTO fixture VALUES (?,?)", ((i,100000+i) for i in range(5000)))
                db.commit()
                result["sqlite_ok"]=db.execute("SELECT count(*) FROM fixture").fetchone()==(5000,)
            result["sqlite_seconds"]=round(time.monotonic()-t,3)
            ready=root/"node-ready"
            child=subprocess.Popen(["node","-e","const b=Buffer.alloc(24*1024*1024,1); require('fs').writeFileSync(process.argv[1],String(b.length)); setInterval(()=>{if(b.length!==25165824)process.exit(1)},1000)",str(ready)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            deadline=time.monotonic()+20
            while not ready.exists() and child.poll() is None and time.monotonic()<deadline: time.sleep(0.1)
            result["node_ok"]=ready.exists() and ready.read_text()=="25165824" and child.poll() is None
            html=root/"fixture.html"; pdf=root/"fixture.pdf"
            pages=[]
            for i in range(12):
                rows="".join(f"<tr><td>Sample {j+1}</td><td>{100000+i*100+j}</td><td>Verified synthetic</td></tr>" for j in range(25))
                pages.append(f"<section><h1>QA report {i+1}</h1><p>Fictitious test data only.</p><svg width='240' height='60'><rect width='240' height='60' fill='#eef2ff'/><path d='M0 50 L50 30 L100 45 L150 12 L240 5' fill='none' stroke='#334155' stroke-width='3'/></svg><table>{rows}</table></section>")
            html.write_text("<!doctype html><meta charset=utf-8><style>@page{size:A4;margin:14mm}body{font:12px Arial}section{break-after:page}section:last-child{break-after:auto}td{padding:3px 12px;border-bottom:1px solid #ddd}</style>"+"".join(pages),encoding="utf8")
            chrome=shutil.which("chromium") or shutil.which("google-chrome")
            if not chrome and os.name=="nt":
                for base in [os.environ.get("PROGRAMFILES",""),os.environ.get("PROGRAMFILES(X86)",""),os.environ.get("LOCALAPPDATA","")]:
                    p=pathlib.Path(base)/"Google"/"Chrome"/"Application"/"chrome.exe"
                    if p.is_file(): chrome=str(p);break
            t=time.monotonic()
            if chrome:
                subprocess.run([chrome,"--headless","--no-sandbox","--disable-dev-shm-usage","--disable-gpu","--no-first-run","--disable-background-networking","--user-data-dir="+str(root/"profile"),"--print-to-pdf="+str(pdf),html.as_uri()],timeout=100,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
                result["pdf_ok"]=pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-")
                result["pdf_bytes"]=pdf.stat().st_size if pdf.exists() else 0
                if artifacts is not None and result["pdf_ok"]:artifacts["report_pdf"]=pdf.read_bytes()
            result["pdf_seconds"]=round(time.monotonic()-t,3)
        except Exception as exc:
            result["failure_type"]=type(exc).__name__
        finally:
            if child:
                child.terminate()
                try: child.wait(timeout=5)
                except subprocess.TimeoutExpired: child.kill();child.wait()
    result["elapsed_seconds"]=round(time.monotonic()-start,3)
    result["memory_after"]=memory()
    result["ok"]=result["sqlite_ok"] and result["node_ok"] and result["pdf_ok"]
    return result

if __name__=="__main__":
    print(json.dumps(run()),flush=True)
