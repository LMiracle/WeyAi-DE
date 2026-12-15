# Docker employee target (Linux/amd64 on Docker Desktop for Windows)

This target installs the existing signed tenant profile and starts the existing `tenant_worker.py`, not the lab sales launcher. The original `employee-v1` binding requires a prepaired native IM donor. For the separate `employee-pair-v1` targeted bootstrap, see the [operator contract](../../qa/validation/docker-pair-target/contract.md) and [`pair-candidate.json`](pair-candidate.json). Docker retirement remains unsupported. Workbench or CLI callers must never convert a Docker error into WSL fallback.

## Preparation contract

- `context` is exactly `desktop-linux`; endpoint is the local Docker Desktop Linux named pipe. `engine_id` is the exact output of `docker --context desktop-linux info --format '{{.ID}}'`.
- `image_id` is the exact `sha256:` plus 64 lowercase hex printed by the build. `relay_id` is the full, 64-lowercase-hex container ID, never a name or prefix. Donor runs with `--network none`, no published/exposed ports, no privileged or host namespace settings. Its direct/native IM and model are reachable **only from the donor loopback namespace**, at `http://127.0.0.1:18443` and `http://127.0.0.1:18444/v1`. Runtime worker joins by `container:<relay_id>`. Do not recreate or restart the donor while its employee is running.
- On both donor and pre-created local `boot_volume`, set `com.weyai.de.tenant`, `com.weyai.de.employee`, `com.weyai.de.instance` to the approved case-preserved IDs; set `com.weyai.de.role` to `relay` and `boot`, respectively. Boot volume must have no local driver options (in particular, no bind/device/remote driver). The volume root must be root-owned and non-group/world-writable. Its only entry is root-owned mode `0600` `/boot.json`; no symlinks, hardlinks or caller-chosen paths.
- `boot.json` fields are exactly `target,revision,digest,public,computer,room,device_token,im_base,model_base`. `target` fields are `tenant,workspace,employee,host,instance`. `public` is the signer Ed25519 public key (64 lowercase hex). `computer`, `room` and the credential are those of the one already paired, assigned device and its owner DM. Use an anonymous stdin pipe for provisioning; never place this JSON or the token in an env file, CLI argument, Docker metadata, image, log, or evidence. The image supports a private one-time `provision` mode documented below.

## Build and provision

From the checkout root on the trusted Windows host, run `python -B deploy/docker-employee/build.py`. The last line returns `image_id` and a unique local tag. The build uses the exact cached glibc/Python base by image ID, verifies the three published DSH payload hashes and the offline Python crypto dependency, sends only allowlisted bytes, and uses no registry, package install, or build network. WSL is used only to read the already pinned build-time crypto cache; the employee and host control paths do not invoke WSL. `candidate.json` records the actual local image ID for the integration lane.

1. Run a private, prepaired native IM/model donor. Keep its service ports loopback-only and unpublished. Get the Docker context, engine, image and donor IDs as above. Create the boot volume with the four scope labels; pass a private value (from a trusted provisioning subprocess or secret manager) by anonymous stdin. Example command shape:

   ```text
   docker --context desktop-linux run --rm -i --pull=never --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges:true --log-driver=none --mount type=volume,source=OWNED_BOOT_VOLUME,target=/boot-data,volume-nocopy sha256:APPROVED_IMAGE_ID provision
   ```

   The expected output is `{"provisioned":true}`; the input must not be echoed or saved to an unprotected file. This helper will not overwrite an existing boot file.
2. Approve the frozen profile and operator binding in DE-Server; call `DockerTarget(binding).call('authorize', target, revision, digest, public=public_key)`. Use the existing release signer for `apply` and a signed `de-activate/1` ticket for `activate`. Do not start the image manually: `activate` is the start command that issues a single-use, root-owned permit. Use `presence` to gate IM navigation; `describe` exposes the safe prequalified container ID and derived state volume. `replace` takes exactly the ID returned by `describe` and retains the native assignment, boot, signed profile and state.

To exercise only run-owned Docker resources, run `python -B qa/validation/docker-target-unit/docker_smoke.py`; basic host contract tests use `python -B -m unittest discover -s qa/validation/docker-target-unit -v`.

## Lifecycle and verification

Host adapter verifies approved engine/image, scoped volumes, donor and any worker by exact ID. Receiver only receives JSON via stdin; apply uses the original signed receiver and inspect re-reads its signed files. Runtime sees just the read-only signed slot, private boot root and durable state (no bind mounts / no Docker socket). The entrypoint reads boot, consumes a root-owned one-use launch permit and drops to UID 65534 with no capabilities. The Python worker is non-dumpable before any SDK child starts; no boot FD, credential-bearing environment, or stdin is available to DSH. Presence queries the worker-owned Unix socket, not Docker liveness.

Activation and replacement use a durable lifecycle journal written before any start/stop/remove. Unknown side effects require operator reconciliation; do not clear the journal, replay the operation, or restart the worker as a shortcut. Replacement verifies the exact expected container and removes it before starting the successor with the same state and native boot. A manual Docker restart cannot reuse its launch permit. A `start_requested` acknowledgement records container start submission, not online IM.
