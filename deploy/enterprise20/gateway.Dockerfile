ARG SERVER=weyai-de16-server:native20
FROM ${SERVER}
COPY --chown=10001:10001 ./ /opt/de-web/
