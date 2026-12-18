FROM weyai-de-lab-r1-im:local AS node
FROM weyai-de-lab-r1-release-server:local
COPY --from=node /usr/bin/node /usr/bin/node
COPY grant16.mjs signed_skill16.py skill16.mjs /enterprise/
USER root
WORKDIR /enterprise
COPY login16.py store.py org16.py bridge16.py fleet16.py provider16.py provision16.py console16.py member16.py member_native.py im_sso17.py admin16.html ./
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
HEALTHCHECK --interval=10s --timeout=4s CMD ["python3","-c","import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3)"]
ENTRYPOINT ["python3","-B","/enterprise/console16.py"]
CMD []
