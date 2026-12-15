# Dedicated Server dependency image. mysql daemon entrypoint is never run.
FROM docker.1ms.run/library/mysql@sha256:d58ac93387f644e4e040c636b8f50494e78e5afc27ca0a87348b2f577da2b7ff AS wheels
ADD --checksum=sha256:35719dc79d4730d30f1c2b6474bd6acda36ae2dfae1e3c16f2051f215df33ce0 https://files.pythonhosted.org/packages/b8/c7/201d3d58f30c4c2bdbe9b03844c291feb77c20511cc3586daf7edc12a47b/cryptography-46.0.7-cp38-abi3-manylinux_2_34_x86_64.whl /wheels/crypto.whl
ADD --checksum=sha256:61d028e90346df14fedc3d1e5441df818d095f3b87d286825dfcbd6459b7ef63 https://files.pythonhosted.org/packages/1f/74/cc4096ce66f5939042ae094e2e96f53426a979864aa1f96a621ad128be27/cffi-2.0.0-cp39-cp39-manylinux2014_x86_64.manylinux_2_17_x86_64.whl /wheels/cffi.whl
ADD --checksum=sha256:e5c6e8d3fbad53479cab09ac03729e0a9faf2bee3db8208a550daf5af81a5934 https://files.pythonhosted.org/packages/a0/e3/59cd50310fc9b59512193629e1984c1f95e5c8ae6e5d8c69532ccc65a7fe/pycparser-2.23-py3-none-any.whl /wheels/pycparser.whl
RUN --network=none set -eu; mkdir /lab-python; for w in /wheels/*.whl; do /usr/bin/python3 -I -m zipfile -e "$w" /lab-python; done

FROM docker.1ms.run/library/mysql@sha256:d58ac93387f644e4e040c636b8f50494e78e5afc27ca0a87348b2f577da2b7ff
COPY --from=wheels /lab-python /lab-python
RUN --network=none /usr/bin/python3 -I -c 'import sys; sys.path.insert(0,"/lab-python"); from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey; assert Ed25519PublicKey'
