ARG BASE
FROM ${BASE}
RUN ["/usr/bin/python3","-IBc","import pathlib, shutil; [shutil.rmtree(p) for p in map(pathlib.Path, ('/opt/wey-lab','/opt/weyai-de/service','/mnt')) if p.exists()]"]
COPY service/ /opt/weyai-de/employee/
COPY crypto/ /usr/local/lib/python3.12/dist-packages/
COPY runtime/ /opt/weyai-de/running/active/
ENV PATH=/usr/bin:/bin LANG=C.UTF-8 HOME=/state
ARG EMPLOYEE_IMAGE=employee-v1
LABEL com.weyai.de.image=${EMPLOYEE_IMAGE}
ENTRYPOINT ["/usr/bin/python3","-IB","/opt/weyai-de/employee/seat.py"]
CMD ["launch"]
