ARG SERVER
FROM ${SERVER}
COPY . /opt/de-web/
ENTRYPOINT ["python3","-B","/enterprise/member16.py"]
