import contextlib, http.server, json, os, pathlib, shutil, sqlite3, subprocess, tempfile, time
def probe():
    result = {"python": True, "node": False, "sqlite": False, "pdf": False}
    try:
        result["node"] = subprocess.check_output(["node", "-e", "console.log(6*7)"], timeout=10).strip()==b"42"
    except Exception: pass
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        root=pathlib.Path(d)
        try:
            with contextlib.closing(sqlite3.connect(root/"sample.sqlite")) as db:
                db.execute("CREATE TABLE sample (value INTEGER)")
                db.execute("INSERT INTO sample VALUES (42)")
                result["sqlite"]=db.execute("SELECT value FROM sample").fetchone()==(42,)
        except Exception: pass
        try:
            chrome=shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
            if not chrome and os.name=="nt":
                for base in [os.environ.get("PROGRAMFILES",""),os.environ.get("PROGRAMFILES(X86)",""),os.environ.get("LOCALAPPDATA","")]:
                    p=pathlib.Path(base)/"Google"/"Chrome"/"Application"/"chrome.exe"
                    if p.is_file(): chrome=str(p);break
            if chrome:
                html=root/"sample.html";pdf=root/"sample.pdf"
                html.write_text("<!doctype html><meta charset=utf-8><h1>Infrastructure QA</h1><p>Synthetic test only.</p>",encoding="utf-8")
                # Fixed local fixture only; no external browsing or arbitrary inputs.
                subprocess.run([chrome,"--headless","--no-sandbox","--disable-dev-shm-usage","--disable-gpu","--no-first-run","--no-default-browser-check","--disable-background-networking","--user-data-dir="+str(root/"profile"),"--print-to-pdf="+str(pdf),html.as_uri()],timeout=60,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
                result["pdf"]=pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-")
        except Exception: pass
    result["ok"]=all(result.values())
    return result
if __name__=="__main__":
    checks=probe()
    import bench
    import uuid
    boot_id=uuid.uuid4().hex
    artifacts={}
    benchmark=bench.run(artifacts=artifacts)
    import persistence_qa
    persistence=persistence_qa.run(artifacts=artifacts,boot_id=boot_id)
    artifacts.clear()
    checks.update({'boot_id':boot_id,'build_sha':os.environ.get('RENDER_GIT_COMMIT','unknown')[:40]})
    print(json.dumps(persistence),flush=True)
    print(json.dumps(benchmark),flush=True)
    print(json.dumps(checks),flush=True)
    if os.environ.get("QA_ONCE")=="1":
        raise SystemExit(0 if checks["ok"] else 1)
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/","/api/health","/api/benchmark","/api/persistence"):
                self.send_error(404);return
            body=json.dumps(persistence if self.path=="/api/persistence" else benchmark if self.path=="/api/benchmark" else checks).encode()
            self.send_response(200 if checks["ok"] else 503)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers();self.wfile.write(body)
    http.server.ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","10000"))),Handler).serve_forever()
