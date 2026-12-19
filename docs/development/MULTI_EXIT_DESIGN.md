# Multi-Exit Manager — implementation design

## Goal

Manage multiple independent VLESS REALITY TCP Vision exit VPSs through one entry VPS. The first release imports ready-made VLESS links and uses native Xray outbounds, balancers and Observatory. It does not provision remote VPSs.

## Safety boundaries

- The existing standard cascade remains unchanged and independent.
- Multi-Exit must refuse activation when the standard cascade is present or partially configured.
- Never take ownership of an outbound, routing rule, balancer or selector unless it is explicitly namespaced and recorded by this manager.
- Never store UUIDs, passwords, private keys or full VLESS links in the manifest. The Xray config remains the source of connection credentials.
- No direct fallback is allowed when all exits are unavailable. The manager-owned fallback is a dedicated blackhole outbound.
- Every future mutation follows candidate → validation → apply → readback → health check → rollback.
- First milestone is read-only: manifest validation, Xray template inspection and conflict detection. No panel write API is called.

## Manifest

Path: /etc/x-ui-auto-nginx/multi-exit.json

Version 1 fields: schema_version, enabled, strategy, observatory and exits. Strategy is one of random, roundRobin, leastPing or leastLoad. Observatory stores probe URL, interval and timeout. Exit records store stable id, Xray tag, label, host, port, transport and enabled state. Secrets and imported links are intentionally excluded.

## Namespacing

Generated Xray tags use the reserved mx- prefix: exits use mx-exit-ID, balancer uses mx-balancer, fallback uses mx-blackhole. Observatory and balancer selectors must be constrained to manager-owned tags. Prefix selectors are dangerous if they can match unrelated outbounds; generated names and conflict checks must remain isolated.

## Conflict detection

Before any future write: validate Xray outbounds/routing structures; detect standard cascade artifacts (cascade-exit or CASCADE - RU / RU2 / EXIT comments); detect partial Multi-Exit artifacts; detect collisions with reserved mx- tags; detect overlapping balancers/selectors; preserve foreign config and reject ambiguous ownership.

## Planned interface

The existing menu item 5. Cascade will ask whether to open standard cascade or Multi-Exit Manager. The existing cascade flow remains behaviorally unchanged.

Multi-Exit submenu: add exit (import VLESS link), list/manage exits, configure balancing, configure monitoring, check exits, status, disable Multi-Exit, back.

## Delivery stages

1. Read-only skeleton, schema validation, conflict detection and unit tests.
2. VLESS link parser and outbound builder with tests.
3. Transactional add/remove operations with readback and rollback.
4. Observatory and balancer generation, fail-closed fallback and health tests.
5. Menu integration and bilingual UI tests.
6. Full CI pass and review before merge.

## Supported initial transport

VLESS REALITY over TCP with XTLS Vision. Future transports should be added through isolated adapters.
