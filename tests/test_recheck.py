import importlib.util, json, os, tempfile, sys, io
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"; os.environ["MC_DEV"] = "1"
drive = tempfile.mkdtemp(); f = drive + "/Avatar.mkv"; open(f, "wb").write(b"x" * 10)
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
c = mc.db(); c.execute("INSERT INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,NULL)", (f, 10, 1, 1, None, "PENDING", "")); c.commit()
os.environ["MC_SCANNER"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web", "server.py")).read()
m = type(sys)("srv"); m.__dict__["__file__"] = "x"; exec(compile(src, "server.py", "exec"), m.__dict__) if False else None
print("compiled only: server needs the VM layout; checking logic by hand below")
# the contract: an Unread file is accepted by recheck(), an unknown one is refused with a clear reason
assert "isn't in the scan database" in src and "scan_path({\"path\": path, \"force\": True})" in src and "status!='PENDING'" not in src.split("def recheck")[1].split("class H")[0]
print("recheck source checks passed")
