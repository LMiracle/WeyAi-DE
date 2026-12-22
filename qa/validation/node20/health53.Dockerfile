FROM weyai-de16-worker:recover26
HEALTHCHECK --interval=10s --timeout=4s --retries=1 CMD ["/usr/bin/python3","-c","import pathlib,urllib.request,sys;sys.exit(53) if pathlib.Path(\"/tmp/qa-unhealthy\").exists() else urllib.request.urlopen(\"http://127.0.0.1:8080/health\",timeout=3).close()"]
