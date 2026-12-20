# Offline Linux/amd64 build from local, staged DE runtime images. Context: repository root.
ARG PY_IMAGE=weyai-de-lab-r1-worker:local
ARG NODE_IMAGE=weyai-de-lab-r1-im:local
FROM bash:5.2.37@sha256:701e19c30ead64b732afc16b62d291b0e45bf5d357e526f9e552a8c90bb72d57 AS shelltools
FROM ${NODE_IMAGE} AS js
FROM ${PY_IMAGE} AS py
FROM scratch AS runtime
COPY --from=py /lib/ /lib/
COPY --from=py /lib64/ /lib64/
COPY --from=py /usr/lib/python3.12/ /usr/lib/python3.12/
COPY --from=py /usr/bin/python3 /usr/bin/python3
RUN ["/usr/bin/python3", "-c", "import os; os.makedirs('/etc',exist_ok=True); open('/etc/nsswitch.conf','w').write('hosts: files dns\\n')"]
COPY --from=js /usr/bin/node /usr/bin/node
COPY --from=shelltools /usr/local/bin/bash /opt/lines/bash
COPY --from=shelltools /bin/busybox /opt/lines/busybox
COPY --from=shelltools /lib/ld-musl-x86_64.so.1 /lib/ld-musl-x86_64.so.1
COPY --from=shelltools /usr/lib/libncursesw.so.6.6 /usr/lib/libncursesw.so.6
ENV PATH=/usr/bin LANG=C.UTF-8 HOME=/data PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY de-client/resident/model_bridge.py de-client/resident/group_peer.py de-client/resident/group_turn.py de-client/resident/employee_identity.py de-client/resident/resident_capability.py de-client/resident/turn_host.py de-client/resident/employee_runtime.py de-client/resident/direct_peer.py de-client/resident/
COPY de-client/group/*.mjs de-client/group/
COPY dist/enterprise16-deps/ /opt/sheet/
ENV PYTHONPATH=/opt/sheet TMPDIR=/tmp
COPY de-client/enterprise16/worker16.py de-client/enterprise16/knowledge26.py de-client/enterprise16/sheet16.py de-client/enterprise16/lineplan16.py de-client/enterprise16/
RUN ["/usr/bin/python3", "-c", "import os; os.mkdir('/data',0o700); os.chown('/data',10001,10001)"]
USER 10001:10001
EXPOSE 8080
VOLUME ["/data"]
HEALTHCHECK --interval=15s --timeout=4s CMD ["/usr/bin/python3","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3).close()"]
ENTRYPOINT ["/usr/bin/python3","-B","de-client/enterprise16/worker16.py"]
FROM runtime AS tests
COPY qa/validation/v16/test_worker16.py qa/validation/v16/
ENTRYPOINT ["/usr/bin/python3","-B","qa/validation/v16/test_worker16.py","-v"]
FROM runtime AS worker
