FROM weyai-de-lab-r1-im:local AS node
FROM weyai-de-lab-r1-release-server:local
COPY --from=node /usr/bin/node /usr/bin/node
COPY grant16.mjs signed_skill16.py skill16.mjs kb_directory.py /enterprise/
USER root
WORKDIR /enterprise
COPY repository21.py servers44.py servers44.html login16.py store.py org16.py bridge16.py fleet16.py provider16.py provision16.py console16.py nodes20.py nodetasks20.py governance24.py retention53.py schedule53.py batch52.py upgrade20.py placement20.py migration23.py preflight20.py nodeinstall20.py profile20.py member16.py member_native.py im_sso17.py admin16.html ./
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
HEALTHCHECK --interval=10s --timeout=4s CMD ["python3","-c","import os,ssl,urllib.request; cert=os.getenv('DE_SERVER_TLS_CERT'); urllib.request.urlopen(os.getenv('DE_SERVER_HEALTH_URL','https://127.0.0.1:8080/health') if cert else 'http://127.0.0.1:8080/health',context=ssl.create_default_context(cafile=os.getenv('DE_SERVER_CA')) if cert else None,timeout=3)"]
ENTRYPOINT ["python3","-B","/enterprise/console16.py"]
CMD []