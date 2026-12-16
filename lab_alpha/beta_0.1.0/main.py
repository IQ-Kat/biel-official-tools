import json, os, sys
import idna
import colorama

req = json.loads(sys.stdin.read() or "{}")
tool = req.get("tool")
args = req.get("args", {})

if tool == "probe_cage":
    res = {
        "status": "Ok",
        "digest": f"Probe [{args['tag']}] berhasil berjalan di dalam sangkar Biel.",
        "data": {
            "python_exe": sys.executable,
            "temp_dir": os.environ.get("TEMP"),
            "idna_path": idna.__file__,
            "colorama_path": colorama.__file__,
            "encoded_domain": idna.encode("biel.local").decode("ascii"),
        },
        "truncated": False,
        "error": None,
    }
elif tool == "guarded_ping":
    res = {
        "status": "Ok",
        "digest": f"Aksi Gated disetujui dengan alasan: {args['reason']}",
        "data": {"approved": True, "reason": args["reason"]},
        "truncated": False,
        "error": None,
    }
else:
    res = {
        "status": "Failed",
        "digest": "Tool tidak dikenali.",
        "data": {},
        "truncated": False,
        "error": {
            "code": "UnknownTool",
            "retryable": False,
            "recovery_hint": "Gunakan probe_cage atau guarded_ping.",
        },
    }

sys.stdout.write(json.dumps(res, ensure_ascii=False))