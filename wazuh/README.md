# Wazuh lab integration

The rules in this directory are tailored to this application's actual routes and
log fields. They replace the generic `data.http.*`, `data.process.*`, and
`data.net.*` assumptions in the original draft.

The detection strategy is deliberately generalized:

- SQL injection inspection applies to every non-static web endpoint and records
  only a boolean indicator, not request bodies.
- template-expression probes use the engine-independent
  `TEMPLATE_INJECTION_PROBE` event with `details.engine` and `details.sink`.
- archive execution is detected because `tar` is outside the web workload's
  process allowlist, not because a particular `/tmp` filename was used.
- outbound network detection uses an allowed-port baseline instead of known C2
  port numbers.

## Install

1. Collect the web container's stdout with the Wazuh agent. The log line passed
   to Wazuh must still contain `app_event { ... }` or
   `security_event { ... }`.
2. Copy `local_decoder.xml` to
   `/var/ossec/etc/decoders/hospital_decoder.xml`.
3. Copy `local_rules.xml` to
   `/var/ossec/etc/rules/hospital_rules.xml`.
4. Collect `/var/log/audit/audit.log` with `log_format` set to `audit`.
5. If network rules are required, collect Suricata `eve.json` with
   `log_format` set to `json`.
6. Use an agent group dedicated to the hospital web host. The Audit and
   Suricata rules must not be deployed globally without scoping.

## Baselines to customize

The example network baseline permits destination ports `53`, `443`, and `5432`.
Replace these with the ports the application actually needs. Feed rule `100150`
only outbound flows; otherwise inbound client connections to the web service
will be false positives. If the network log supplies a normalized direction
field, add an `outbound` field condition to that rule.

Rules `100140`-`100144` assume that Audit events come from a dedicated web
workload agent/group. In a shared host, additionally filter by the web
application UID, container/cgroup, or executable ancestry before enabling them.

## Required Audit coverage

Capture `execve` for the UID that runs the web application. A lab-wide rule for
both architectures is:

```text
-a always,exit -F arch=b64 -S execve -k hospital-app-exec
-a always,exit -F arch=b32 -S execve -k hospital-app-exec
```

For a less noisy deployment, add `-F euid=<APP_UID>`. In the current Dockerfile
the application runs as root, so hardening the image to use a dedicated
non-root UID is recommended before narrowing the rule.

## Validation

Before restarting the manager, test representative *raw, one-line* events:

```text
/var/ossec/bin/wazuh-logtest -v
```

At minimum verify:

- `app_event` decodes as `hospital-app-event`.
- `security_event` decodes as `hospital-security-event`.
- an Audit `EXECVE` record exposes its assembled command as `audit.command`.
- a Suricata flow exposes `event_type` and `dest_port`.

Then restart the manager:

```text
systemctl restart wazuh-manager
```

The repository does not include a Wazuh manager, so final engine validation
must be run on the lab's Wazuh server.
