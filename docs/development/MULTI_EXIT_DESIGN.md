# Multi-Exit Manager — implementation design

## Goal

Manage multiple independent VLESS REALITY TCP Vision exit VPSs through one entry VPS. The first release imports ready-made VLESS links and uses native Xray outbounds, balancers and Observatory. It does not provision remote VPSs.

## Implemented architecture

- The existing standard Cascade remains an independent menu option and retains its own implementation.
- Multi-Exit is available under **5. Cascade → 2. Multi-Exit Manager**.
- The manager imports one VLESS REALITY TCP Vision link per exit; exit IDs are stable and unique.
- The versioned manifest is stored at `/etc/x-ui-auto-nginx/multi-exit.json`. It contains only non-secret metadata. Imported links, UUIDs and REALITY keys are not copied into the manifest.
- Xray outbounds and manager-owned routing, balancer, Observatory and blackhole fallback resources use the `mx-` namespace.
- The balancer supports `random`, `roundRobin`, `leastPing` and `leastLoad`.
- Observatory probes `https://www.gstatic.com/generate_204` by default, at a `1m` interval with a `5s` timeout.
- The blackhole fallback prevents silent direct routing when no exit is available.
- Health checks can be requested from the menu.

## Safety and ownership

- Multi-Exit refuses activation when standard Cascade artifacts or ambiguous Xray configuration are detected.
- It does not take ownership of foreign outbounds, routing rules, balancers or selectors.
- Every mutation follows candidate → validation → probe (where applicable) → apply → readback → health check → rollback.
- The manifest store uses atomic replacement, root ownership and restrictive permissions.
- Panel credentials and imported links cross the adapter boundary through NUL-delimited stdin. They are not passed as command-line arguments or written to logs.
- The existing standard Cascade path is preserved and tested separately.

## User workflow

1. Prepare one VLESS REALITY TCP Vision client link on each exit VPS.
2. On the entry VPS, open **5. Cascade → 2. Multi-Exit Manager**.
3. Add each exit with a unique ID, display label and VLESS link.
4. Review status and choose a balancing strategy.
5. Configure Observatory if the defaults are unsuitable; run a manual health check when needed.
6. Remove individual exits or disable Multi-Exit entirely from the submenu.

## Validation

Unit tests cover manifest validation, Xray inspection and conflict detection, outbound parsing, balancing, Observatory, health checks, routing, adapter isolation, transactional writes and rollback. Menu tests cover both English and Russian labels, command/secret separation and helper staging. CI is still required on the final branch HEAD before the draft PR can be marked ready.

## Supported initial transport

VLESS REALITY over TCP with XTLS Vision. Other transports are outside the first release and require separate adapters and tests.
