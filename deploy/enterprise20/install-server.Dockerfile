# Build with the WeyAi-DE repository root as context. Only prebuilt, reviewed Linux binaries.
FROM weyai-de16-server:install-base
COPY --chmod=0555 dist/node20/de-bootstrap /usr/local/bin/de-bootstrap
COPY --chmod=0555 dist/node20/de-node-n2 /opt/de-node/de-node
COPY deploy/enterprise20/de-node.service /opt/de-node/
COPY deploy/enterprise20/linux/install.py deploy/enterprise20/linux/bundle.py /opt/de-node/linux/
