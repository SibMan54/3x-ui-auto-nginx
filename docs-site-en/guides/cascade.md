---
title: "Cascade with multiple exit servers: step-by-step setup"
description: "Step-by-step setup of a cascade with one entry VPS and multiple exit VPS instances using Multi-Exit Manager."
---

# Cascade with multiple exit servers: step-by-step setup

This guide explains how to set up a cascade in 3X-UI AUTO NGINX. The examples use the recommended layout of **one entry VPS and two independent exit VPS instances**. Prepare a separate server and VLESS link for every additional exit. Multi-Exit Manager can connect more exits: there is no fixed limit in the manager; the practical limit depends on VPS and panel resources. Standard Cascade supports one exit; use Multi-Exit Manager for multiple exits. The main cascade rules and panel forms were checked against the project and 3x-ui 3.12.0 source code on November 30, 2026. Test connectivity between your own VPS instances on your network.

**Where to start:** first read the [server and domain requirements](#cascade-requirements), then choose your situation.

- [I have a new entry VPS and new exit servers](#cascade-new-exit) - prepare the entry server and each exit VPS.
- [The entry VPS or some exit VPS instances are already installed](#cascade-existing-exit) - check existing servers without reinstalling.
- [All VPS instances are already installed](#cascade-existing-both) - check the entry server and every exit.

When the entry server and at least one exit are ready, proceed to [connecting the servers](#cascade-connect). For the recommended layout, prepare two exits and connect them using [Multi-Exit Manager](#multi-exit-manager).

**Manage an existing cascade:** [connect the entry VPS](#cascade-entry-connect) · [verify the setup](#cascade-verify) · [common errors](#cascade-errors) · [disable Cascade](#cascade-disable) · [Backup and migration](#cascade-backup).

!!! warning "Do not reinstall a working server"
    To configure Cascade on an existing VPS, use the latest manager and option 5. There must be no conflicting WARP configuration on the entry VPS; if necessary, [remove it using this guide](#cascade-remove-warp). WARP is allowed on exit VPS instances. Save a Backup of the entry server and every exit outside the VPS instances.

## What a cascade is and why use one

A cascade connects one entry VPS to one or more exit VPS instances. A VPS (Virtual Private Server) is a virtual server you rent from a hosting provider and manage yourself. For clarity, this guide uses a three-server layout: one entry VPS and two exit VPS instances.

In a conventional setup, your device connects directly to a VPS abroad. A cascade adds an intermediate server, for example in Russia.

``` { .text .no-copy }
Phone, computer or router
             |
             v
     Entry VPS (Russia)
             |
             v
     +--> Exit VPS 1 (Europe) -------------+
     |                                      |
Entry VPS (Russia)                          +--> Internet
     |                                      |
     +--> Exit VPS 2 (another region) ------+
```

Each server has its own role.

The **entry VPS** accepts connections from your devices. Its address is the one you use in client apps. It determines where to send traffic: directly to the internet or through one of the Multi-Exit exits.

The **exit VPS instances** accept traffic from the entry server and send it to destination websites and services. Multi-Exit Manager distributes matching traffic across available exits according to the selected strategy. With direct egress through a specific server, websites see that server's public IP address.

This setup may help when a direct connection to a server abroad is unstable but connections through a Russian VPS remain available.

However, a cascade cannot guarantee access through every kind of blocking. The connection between the Russian VPS and the VPS abroad must also work. The extra server increases latency and may limit overall throughput.

### How traffic is routed

By default, 3X-UI AUTO NGINX configures the following rules:

- Russian domains in `geosite:category-ru` are accessed directly through the entry VPS.
- Russian IP addresses in `geoip:ru` also use direct egress.
- Other matching traffic goes through the Multi-Exit balancer and one of the available exit VPS instances, unless earlier rules have already handled it.

This means the cascade **does not route absolutely all traffic through the VPS abroad**. If necessary, you can change the routing of Russian websites after setup.

## 1. What you need {#cascade-requirements}

Prepare the following:

1. **Three VPS instances for the recommended layout:** one entry server and two independent exit servers. Prepare additional exit VPS instances as needed — Multi-Exit Manager has no fixed exit-count limit.
2. A supported OS on each server: Ubuntu 24.04 LTS, Ubuntu 26.04 LTS or Debian 13. A fresh OS is needed only for a new installation.
3. Two domains or subdomains per VPS: one for the panel and one for REALITY.
4. SSH access to all servers with the ability to work as `root`.
5. Access to the domains' DNS records so you can point them to the appropriate servers.
6. Working 3X-UI AUTO NGINX installations on the entry VPS and every exit VPS before connecting them. Do not reinstall an existing working server.

Incoming TCP ports 80 and 443 and UDP port 443 must be accessible on the entry VPS and every exit VPS. If you use DNS-over-TLS (DoT), TCP 853 is also required.

You do not need to install a separate management panel, manually set up an inter-server VPN or edit the Xray configuration to create a cascade.

### Example domain layout

Suppose you own `example.com`.

| Purpose | Subdomain |
|---|---|
| Russian VPS panel | `ru-panel.example.com` |
| Russian VPS REALITY | `ru-reality.example.com` |
| VPS abroad panel | `eu-panel.example.com` |
| Exit VPS 1 REALITY | `eu1-reality.example.com` |
| Exit VPS 2 panel | `eu2-panel.example.com` |
| Exit VPS 2 REALITY | `eu2-reality.example.com` |

These are fictional addresses. Replace them with your own.

The Russian subdomains must point to the entry VPS IP address. Each exit VPS must have its own pair of subdomains pointing to that server. Add two more subdomains for every additional exit.

For IPv4, you normally create DNS records of type `A`. If you use IPv6, also check `AAAA` records: they must not point to a different or unreachable server.

## 2. Where to rent a Russian VPS

For the Russian entry server, consider [HSVDS](https://hsvds.ru/signup/?refid=20250713-2415361-221).

The author of 3X-UI AUTO NGINX tested this provider as a cascade entry server. Its low cost, connection speed and ability to run several small services on one VPS made it attractive.

At the time this article was prepared, HSVDS offered the following entry-level configuration:

| Specification | Value |
|---|---|
| CPU | 1 vCPU Intel Xeon Gold |
| RAM | 1 GB |
| Storage | 10 GB SSD |
| Traffic | Unlimited |
| Public IPv4 | Included |
| Price | **RUB 185.76/month** |

The tested configuration ran 3X-UI AUTO NGINX, AdGuard Home and Telegram Web Proxy Manager simultaneously, with some RAM still available.

However, 1 GB of RAM and 10 GB of storage is a minimum configuration, not a universal recommendation. For additional services, large logs and backups, consider 2 GB of RAM and 20 GB of storage or a plan that allows resource upgrades.

On a server with 1 GB of RAM, swap can be useful. This is disk space Linux can use when RAM is low. Our installer automatically creates a 1 GB swap file when conditions permit. If swap already exists or there is not enough free space, automatic creation is skipped.

You can register with HSVDS using the [project's referral link](https://hsvds.ru/signup/?refid=20250713-2415361-221). Under the provider's published terms, new users receive a bonus of **20% of their first deposit**. The project also receives a referral reward. Using this link is optional.

Prices and terms can change, so check the selected configuration on the provider's website before paying.

Choose a VPS provider for each exit that offers an address reachable from the entry VPS and stable connectivity. For two exits, you can use different providers or different locations from one provider.

## 3. Prepare the servers for Cascade

Perform Installation **only on new VPS instances**. If the entry VPS or any exit VPS is already working, use the relevant readiness checks. Repeat the preparation steps for every exit VPS. Configure the cascade after preparing the entry server and all selected exits.

### A new VPS abroad {#cascade-new-exit}

#### Step 1. Connect to the VPS abroad

Connect via SSH using Termius or PowerShell. If you did not log in as root, run `sudo -i`. [How to set up SSH access](ssh-keys.md).

#### Step 2. Install the project

Run **on the new VPS abroad as root**:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

Do not choose Installation on a working VPS: it deletes previous managed data. On a new VPS, choose **1. English → 1. Installation**. See the [getting started guide](../start.md) for details.

#### Step 3. Answer the installer prompts

The standard settings are sufficient for an ordinary cascade.

| Prompt | What to choose |
|---|---|
| Panel domain | Panel subdomain of the VPS abroad |
| REALITY domain | REALITY subdomain of the VPS abroad |
| Enhanced security | `Y` if the proposed settings suit you |
| Additional connections | `N` if not needed yet |
| Russian websites through WARP | You can choose `N` for the initial setup |
| AdGuard Home | Optional; `N` for a simple cascade |
| Automatic client creation | Optional |

Cascade requires the standard **VLESS + REALITY** connection. The installer creates it automatically.

You do not need to enable the optional VLESS XTLS Vision connection: Cascade uses the existing REALITY inbound with Vision for the inter-server link.

Cloudflare WARP is allowed on the exit VPS. For the initial setup, however, it is simpler to leave it disabled so route verification is easier.

After installation, save the panel address, username and password.

Open the panel in your browser and make sure Xray is running and the standard REALITY connection is enabled.

The first exit VPS is ready. Repeat these steps for the second and every additional exit server. Then proceed to [preparing the entry VPS](#cascade-new-entry) or [checking an existing entry VPS](#cascade-existing-both).

### An existing VPS abroad {#cascade-existing-exit}

Open its 3x-ui panel. Check that Xray is running, the standard VLESS REALITY inbound is enabled and reachable externally on TCP/443. Make sure the panel and REALITY domains point to this server and that you can log in via SSH with root privileges. WARP is allowed on the exit server. Do not reinstall.

If the Russian VPS is new, continue to the next section. If it is already installed, proceed to [checking both servers](#cascade-existing-both).

### A new Russian VPS {#cascade-new-entry}

Connect to the Russian VPS via SSH. If your hosting provider supplied the `ubuntu` account or another regular user, log in with it and run `sudo -i`. There is no need to enable direct root login separately.

Run **on the new Russian VPS as root**:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

If the VPS is already configured, do not run Installation: it deletes managed data. Proceed to [checking both servers](#cascade-existing-both). On a new VPS, choose **1. English → 1. Installation**.

!!! warning "WARP on the entry server"
    Answer **N** to the Cloudflare WARP prompt. Otherwise, you will have to remove conflicting settings before connecting Cascade.

For a new Russian VPS, use the following answers:

| Prompt | What to choose |
|---|---|
| Panel domain | Panel subdomain of the Russian VPS |
| REALITY domain | REALITY subdomain of the Russian VPS |
| Enhanced security | `Y` if the settings suit you |
| Additional connections | `N` if not needed |
| Russian websites through WARP | **`N`** |
| AdGuard Home | Optional; `N` for a simple cascade |
| Automatic client creation | `Y` to test from a device |

After installation, check that:

- the Russian VPS panel opens;
- Xray is running;
- an ordinary client has been created;
- its subscription is accessible.

Now check the readiness of both servers.

### All VPS instances are already installed: readiness check {#cascade-existing-both}

Make sure the panel, Xray and standard REALITY work on the entry VPS and every exit VPS. On the entry server, you need an ordinary client or subscription to test traffic. Verify SSH access to all VPS instances and save current [backups](backup.md) outside the servers before changing the configuration.

**WARP must not be configured on the Russian entry VPS.** If it is already present, first [remove the conflicting WARP settings](#cascade-remove-warp). WARP is allowed on the exit VPS abroad. If Cascade is already connected, do not create a key again: proceed to [verifying the working cascade](#cascade-verify).

Once both servers are ready, connect them.

## 4. Create the standard Cascade key {#cascade-connect}

This section describes the **standard Cascade with one exit VPS**. If you are setting up the recommended layout with two or more exits, do not use the standard connection steps in section 5. Prepare a separate VLESS link on every exit server, then go to the [Multi-Exit Manager](#multi-exit-manager) section and add all exits there.

For standard Cascade, create one key on the selected exit VPS:

Connect to it via SSH. If you did not log in as root, run `sudo -i` first. **On the VPS abroad as root**, download and launch the latest manager:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

Do not choose Installation again: on a working server, you only need the manager.

Choose **5. Cascade → 1. Create key (exit server)**.

The manager asks for the username and password of this server's 3x-ui web panel.

The entered credentials are hidden and are not saved by the manager.

The manager creates a dedicated `cascade` client on the standard REALITY inbound and displays a `vless://` key link. Copy it in full.

**Do not publish it in chats, forums or GitHub Issues.** It contains the information needed to connect to the exit server. Anyone with this link can use the created client.

### What appears in the 3x-ui panel

The exit VPS will have a dedicated enabled `cascade` client with Vision and no traffic limit or expiration. Other clients and inbounds are not changed. The inter-server connection uses external TCP/443, not internal port 8443.

<a id="cascade-entry-connect"></a>

## 5. Connect the entry VPS to one exit

**This section is only for standard Cascade with a single exit server.** For two or more exits, use Multi-Exit Manager in section 9: it creates the required outbounds, balancer and routing rules for all registered servers.

Now switch to the Russian server, which is the entry server. If you did not log in as root, run `sudo -i` first.

**On the Russian VPS as root**, download and launch the latest manager:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

Choose:

**5. Cascade → 2. Connect exit server (entry server)**

The manager again asks for a username and password, this time for the **Russian VPS's panel**.

When the manager asks for the key, paste the `vless://` link copied from the exit VPS. It checks connectivity and potential routing conflicts automatically.

Note that the link is visible in the terminal when pasted. Do not record your screen or publish screenshots containing the key.

Wait for the message `Cascade connected.`

**Applying the changes may restart Xray and briefly interrupt existing user connections.**

If validation fails, the manager attempts to remove the changes it made. The rollback result is reported separately. Do not assume rollback succeeded if the manager could not verify it.

## 6. What standard Cascade creates in 3x-ui

This section describes resources created by **standard Cascade with one exit**. Multi-Exit Manager uses separate outbounds prefixed with `mx-exit-`, a balancer and its own routing rules; see section 9 for details.

Open the 3x-ui management panel on the entry server.

### Outbound connection

Under **Xray → Outbounds**, you will see:

`cascade-exit`

This is a VLESS connection with REALITY to the VPS abroad.

It contains settings from the key link you received, including the address, port, UUID and REALITY parameters.

Its purpose is to forward matching traffic from the Russian VPS to the VPS abroad.

It is not a new inbound for your phone. Client apps continue to use their existing profiles for the Russian server.

### Routing rules

Three rules will appear under **Xray → Routing**.

| Rule | Condition | Action |
|---|---|---|
| `CASCADE - RU` | `geosite:category-ru` | `direct` |
| `CASCADE - RU2` | `geoip:ru` | `direct` |
| `CASCADE - EXIT` | TCP and UDP | `cascade-exit` |

The rules are appended to the existing list. Xray processes them in order, so earlier rules may catch some traffic.

For example, if a custom rule for YouTube with another outbound appears above the cascade rules, it retains priority.

The panel's standard rules for the service API, local addresses and BitTorrent are also preserved.

### What does not change

After enabling Cascade:

- existing clients are not deleted;
- their UUIDs and subscription links stay the same;
- no new client profiles are required on the entry VPS;
- the standard REALITY, XHTTP and Hysteria2 inbounds are preserved;
- domains and HTTPS certificates are not replaced.

Users keep connecting as before, while Xray on the entry server chooses the onward route.

## 7. Verify that Cascade works {#cascade-verify}

For standard Cascade with one exit, verify in three stages: status, exit IP and Russian websites. If Multi-Exit is configured, check it through **5. Cascade → 2. Multi-Exit Manager → 1. Status** and run the manual exit health check (section 9).

### Step 1. Check status in the manager

For standard Cascade, check the exit role on the selected exit VPS. Connect via SSH, run `sudo -i` if necessary, then download and launch the latest manager **as root**:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

Choose **5. Cascade → 3. Status**.

The exit role should be ready and the `cascade` client enabled.

On the Russian VPS, also launch the latest manager as root using the same command and choose the same option:

**5. Cascade → 3. Status**

The entry role should be shown as configured and Xray as running.

Now test a real connection from a device.

### Step 2. Test the connection from a device

On your phone, computer or router:

1. Connect using an ordinary profile for the Russian VPS.
2. Make sure the app actually sends the test traffic through the proxy.
3. Open [ipify.org](https://www.ipify.org/) or [ifconfig.me](https://ifconfig.me/).
4. Compare the displayed IP address with the public IP of the VPS abroad.

With ordinary direct egress through standard Cascade, the IP of the selected exit VPS should be displayed. With Multi-Exit, the IP may match any available exit according to the balancing strategy; repeat the test if you want to observe how new connections are distributed.

If you see the Russian IP, check routing rules and the client app's operating mode. The request may be going directly or matching a different rule.

If WARP is enabled on the exit VPS, some requests may exit through Cloudflare. Take this into account when testing.

### Step 3. Check Russian websites

Open a few Russian services you normally use.

By default, Russian domains and IPs from the geodata use the entry VPS. Geodata coverage may differ from your expectations.

## Optional: send Russian traffic through the exits

If you use standard Cascade with one exit and want Russian resources to exit through it, open **Xray → Routing** on the entry VPS and disable these rules:

- `CASCADE - RU`
- `CASCADE - RU2`

Leave `CASCADE - EXIT` enabled. Click the main **Save** button on the Xray page and repeat the device test. If the result is not suitable, enable both Russian rules again and save the configuration.

For the initial setup, keep the standard routing.

<a id="cascade-errors"></a>

## 8. Common errors and solutions

### WARP is already installed on the Russian VPS {#cascade-remove-warp}

This is one of the most common conflicts.

When you try to connect, the manager detects WARP and refuses to change the cascade configuration.

The reason is that both WARP and Cascade create routing rules that affect outbound selection.

**How to fix it:**

First, save a [Backup](backup.md) outside the VPS. Changing routing may briefly interrupt connections. Remove only the listed WARP settings, not other outbounds or custom rules.

1. Open the Russian VPS panel.
2. Go to **Xray → Routing**.
3. Find the WARP-owned rules `WARP - RU`, `WARP - RU2` and `WARP - RU3`.
4. Delete these rules.
5. Go to **Xray → Outbounds**.
6. Delete the `warp-masque` outbound.
7. Click the main **Save** button on the Xray page. Verify that Xray works and your ordinary connection is still available.
8. If you are preparing the servers for the first time, return to [checking both VPS instances](#cascade-existing-both). If you already have the exit VPS key, retry connecting Cascade through the manager.

Disabling WARP rules alone is not enough: the manager detects rules with these names even when disabled.

WARP is allowed on the exit VPS abroad.

### Could not connect to the exit server

This item applies to standard Cascade with one exit. In Multi-Exit, each exit is added and checked separately through the manager menu; follow the validation result for the specific exit.

If the standard Cascade manager reports that the connection test failed, possible causes include:

- the VPS abroad is unreachable from the Russian VPS;
- Xray is not running on the exit server;
- external TCP port 443 is closed;
- the key link was not copied in full;
- domains or REALITY settings have changed;
- the connection between VPS instances is blocked or interrupted.

First, make sure the web panel of the server abroad opens and Xray is working.

On the Russian VPS as root, you can check TCP port reachability:

```bash
timeout 5 bash -c 'echo > /dev/tcp/DOMAIN_NAME/443' && echo "TCP 443 is reachable"
```

Replace `DOMAIN_NAME` with the REALITY domain of the exit VPS.

If the connection succeeds, you will see `TCP 443 is reachable`. On failure, the command ends without this message.

This test only checks whether a TCP connection can be established. It does not verify REALITY, the key or the cascade itself.

If TCP works, try obtaining a new link on the exit VPS and repeat the setup. Use the link from the Create key menu, not an ordinary user subscription.

### The cascade client already exists

On the VPS abroad, the manager may report that a client named `cascade` already exists.

You cannot create another client with the same name.

Open the Clients section of the 3x-ui panel and inspect the existing record.

If it belongs to a previously configured cascade, first check **5. Cascade → 3. Status**. Do not delete it unnecessarily: other entry servers may already use its key.

If the name belongs to an unrelated client you created yourself, rename that client and retry creating the key.

### The manager detected existing routing rules

Cascade appends its rules to the end of the list. If custom rules appear above them, those rules may change the expected route.

The manager warns you about this.

Open **Xray → Routing** and check the rules with the indicated numbers.

If a rule sends all TCP traffic through another outbound, it may make Cascade ineffective. In that case, the manager refuses to connect.

Correct or disable the conflicting rule if you no longer need it.

Do not delete the panel's standard rules.

### Standard Cascade is already connected

If the standard Cascade entry role is already configured or partially configured, it cannot be connected again until standard Cascade is disabled. If you need multiple exits, use the migration offered by the first Add exit operation in Multi-Exit, as described in section 9.

First, open **5. Cascade → 3. Status**.

To replace the VPS abroad, use **4. Disable** on the entry server and connect the new exit after confirming.

### Xray stopped working after connecting Cascade

This can happen because of configuration errors or while new rules are being applied.

The manager checks Xray health and routing after saving. If the checks fail, it attempts to roll back the changes.

Open the panel and check Xray status.

If the manager reports an unverified rollback, also check:

- the `cascade-exit` outbound;
- `CASCADE - RU`, `CASCADE - RU2` and `CASCADE - EXIT` rules;
- remaining custom rules.

Do not blindly retry the connection until you know the actual configuration state.

### Cascade stopped working after a domain change

If you run **2. Change Domains** on the VPS abroad, REALITY connection settings may change.

The old key link will no longer match the exit server's settings.

In this case:

1. Check the exit role status.
2. On the entry VPS, disable the old cascade through the menu.
3. On the exit VPS, obtain a current key link. If needed, recreate the exit role through the standard menu options.
4. Connect again on the entry VPS.

Do not manually change UUIDs, REALITY keys or other settings just to restore an old link.

### Some apps do not work through Cascade

Cascade uses VLESS REALITY with Vision for the inter-server connection.

There is a limitation: **QUIC traffic over UDP/443 does not pass through this cascade**. This may affect apps and websites using HTTP/3.

In addition, AmneziaWG connections are not routed through the exit server in the current implementation.

If an app works directly but not through Cascade, check which transport it uses. Some services may require a different client profile or route.

### An exit VPS is temporarily unavailable

In standard Cascade with one exit, traffic routed through it stops flowing when that exit becomes unavailable. Standard Cascade does not create a backup exit automatically.

With Multi-Exit Manager, available exits can continue serving new connections. If all exits are unavailable, traffic is sent to the standard Xray `blocked` outbound (blackhole).

Connections with a direct route through the Russian VPS may continue working.

To recover, restore exit server availability or reconfigure the entry VPS to use another exit.

<a id="cascade-disable"></a>

## 9. Manage multiple exits: Multi-Exit Manager {#multi-exit-manager}

Multi-Exit Manager connects several independent exit servers to one entry VPS. Xray distributes matching traffic across available exits, while Observatory checks their availability.

**Important:** Configure Multi-Exit on the entry VPS only. Each exit VPS must already have a **VLESS + REALITY + TCP + XTLS Vision** inbound profile. Prepare a separate VLESS link for every new exit. A supported standard Cascade can be adopted by Multi-Exit through the first Add exit operation; ambiguous or incomplete configurations are refused without changes.

### Prepare the exit links

On each exit VPS, open the 3X-UI panel and copy the VLESS link for the client that will be used for the inter-server connection. Check that it uses REALITY over TCP and includes the `xtls-rprx-vision` flow.

Prepare one link per exit. Do not publish these links in chats or diagnostic reports: they contain server access parameters.

### Open Multi-Exit on the entry VPS

Connect to the entry VPS over SSH and launch the manager as root:

```bash
curl -fSL https://github.com/SibMan54/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

In the main menu, choose **5. Cascade → 2. Multi-Exit Manager**. If a standard Cascade is already configured on the entry VPS, the first Add exit operation can offer to migrate it into Multi-Exit.

Perform all remaining operations on the entry VPS. The manager asks for the local panel login and password when it connects to the panel. Input is hidden, and the credentials are not saved.

### Add the first exit

Choose **2. Add exit** in the Multi-Exit menu. The manager first inspects the current Xray configuration. If it detects a supported standard Cascade, it displays the existing exit address and asks for confirmation. Confirming adopts the existing VLESS/REALITY outbound as the first Multi-Exit exit: its connection settings are preserved, and the standard Cascade routing rules are replaced with the Multi-Exit rules. You do not need to paste a new link for this migration.

If no standard Cascade is present, enter:

1. **Display label** — an optional readable name, for example `Europe — server 1`.
2. **VLESS link** — the link copied from the corresponding exit VPS.

The manager validates the link and tests the exit before changing the live configuration. It then applies the changes, reads the configuration back and checks the result. If the standard Cascade is incomplete or ambiguous, migration is refused without changes. If an operation fails, it attempts to restore the previous configuration. If rollback cannot be verified, do not blindly repeat the operation: inspect Xray status and use the project's diagnostics.

To add more independent servers, repeat **2. Add exit** with a new ID and a link from another VPS. There is no fixed two-exit limit; the practical number depends on the server and panel resources.

### Check status and configure balancing

- **1. Status** — displays the Multi-Exit state, strategy and registered exits.
- **4. Balancing strategy** — choose `random`, `roundRobin`, `leastPing` or `leastLoad`. The initial strategy is `roundRobin`.
- **5. Observatory settings** — configure the probe URL, interval and timeout. Defaults are `https://www.gstatic.com/generate_204`, `1m` and `5s`.
- **6. Health check** — manually probes the exits and displays the results.

Observatory tracks exit availability for the balancer. When an exit becomes available again, it can automatically rejoin the balancer's candidate set. If all exits are unavailable, traffic is sent to the standard Xray `blocked` outbound (blackhole). Multi-Exit uses it as the fallback and **does not create, modify or delete** this system outbound. Traffic therefore must not silently fall back to a direct connection.

### Remove an individual exit

To remove only one exit, open **5. Cascade → 2. Multi-Exit Manager → 3. Remove exit** on the entry VPS.

1. Enter the 3x-ui panel username and password for the entry VPS. The credentials are hidden while typing and are not saved.
2. The manager loads the current exit list and displays each exit with a selection number, label and address.
3. Select the number of the exit you want to remove. Check its label and address before confirming.
4. Confirm removal of the selected exit.

Only the selected Multi-Exit outbound and its corresponding manifest entry are removed. The remaining exits, balancer, routing rules and fallback stay configured. Traffic continues through the remaining enabled exits. Active connections may need to reconnect while Xray applies the new configuration.

Removing the last exit changes Multi-Exit to the disabled state. If you need to ensure that all manager-owned resources and its routing rules are removed, use the full disable operation below.

### Fully disable Multi-Exit

To disable Multi-Exit completely, open **5. Cascade → 2. Multi-Exit Manager → 6. Disable Multi-Exit** on the entry VPS.

1. The manager warns that only Multi-Exit-owned resources will be removed and asks for confirmation.
2. Enter the 3x-ui panel username and password for the entry VPS. The credentials are hidden while typing and are not saved.
3. Confirm the disable operation.

The manager removes Multi-Exit-owned exits, the balancer, routing rules and related components, and marks the manifest as disabled. The standard Xray `blocked` outbound, standard Xray rules, user-managed outbounds and other resources must not be removed.

After the operation, check the status through **5. Cascade → 2. Multi-Exit Manager → 1. Status**. Make sure Multi-Exit is disabled and no exits remain. Then verify routing and internet access from a client device. Active connections may need to reconnect while Xray applies the new configuration.

**Important:** do not use **5. Cascade → 4. Disable** in the standard Cascade menu to disable Multi-Exit. That option is intended for the standard setup using the `cascade-exit` outbound and does not replace the full Multi-Exit disable operation.

### Custom routing priority

Multi-Exit rules are appended after existing user rules. An earlier custom rule can therefore intercept some traffic and route it somewhere other than Multi-Exit. The manager detects universal catch-all rules and refuses changes when they make routing ambiguous. Review your rule order in the panel before enabling Multi-Exit.

The base Multi-Exit routing policy sends Russian domains and IP addresses through `direct`, and other TCP/UDP traffic through the Multi-Exit balancer. AmneziaWG traffic is not handled by this routing scheme.

## 10. Disable Cascade

If you no longer need Cascade, remove it through the standard menu.

Recommended order: disable the entry server first, then remove the exit client if necessary.

### On the Russian VPS

Connect via SSH and run `sudo -i` if necessary. Download and launch the latest manager **on the Russian VPS as root**:

```bash
curl -fSL https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest/download/x-ui-latest.sh -o x-ui-latest.sh && bash x-ui-latest.sh
```

Choose **5. Cascade → 4. Disable**.

The manager offers to remove:

- the `cascade-exit` outbound;
- `CASCADE - RU`, `CASCADE - RU2` and `CASCADE - EXIT` rules.

After confirmation, these elements are removed. Other outbounds, standard rules and user profiles are retained.

Client connections still exist, but their routing changes. Check internet access after disabling Cascade.

### On the VPS abroad

If the exit client is no longer used, download and launch the latest manager with the same command **on the VPS abroad as root**. Choose the same option:

**5. Cascade → 4. Disable**

Here, the manager offers to remove the `cascade` client.

Remember: if one exit VPS serves multiple entry servers using a shared key, deleting this client breaks their inter-server connections.

Each removal requires separate confirmation.

<a id="cascade-backup"></a>

## 11. Backups and server migration

Multi-Exit Xray settings (outbounds, routing rules and balancer) are preserved in Backup v3 along with the 3x-ui configuration. However, the Multi-Exit state manifest is stored separately from the panel database at `/etc/x-ui-auto-nginx/multi-exit.json` and is **not included in Backup v3**.

Before migrating or restoring a server, save this file separately with permissions `600` and owner `root:root`. After Restore, put it back at the original path only if the restored Xray configuration matches the manifest. If the Xray database and manifest represent different states, do not run Multi-Exit operations until they have been reconciled: an old manifest may describe exits that no longer exist.

After restoring, check Multi-Exit status, the routing rules and the availability of each exit server. If the manifest was not saved, do not recreate it manually: use the built-in diagnostics and inspect the Xray configuration before setting up Multi-Exit again.

If domains, IP addresses or REALITY settings have changed, the inter-server connection may need to be configured again.

Cascade is preserved during an [in-place update](update.md#why-no-update). After a [fresh installation with client-only transfer](update.md#client-reinstall), you need to set up Cascade again.

After moving to a new server, always check Cascade through **5. Cascade → 3. Status** and separately verify a real connection from a device.

## Continue configuring your cascade

Cascade is now working, but you can extend it with custom rules and a backup exit:

- [Add a second VPS as a node](nodes.md) - manage both cascade panels from one panel and add Moscow connections to clients' existing subscriptions.
- [Add an outbound server](import-reality.md) - add another VPS abroad through the web panel without reinstalling the project.
- [Traffic routing](routing.md) - understand rule priority, Russian exceptions and routes for YouTube, clients or XHTTP.
- [Balancer and backup VPS](balancer.md) - keep the primary exit prioritized and automatically switch to a backup.
- [Telegram web proxy on a Russian cascade](telegram-web-proxy.md#cascade-socks) - use a local SOCKS5 inbound and an exit abroad for Telemt.

## Useful links

- [3X-UI AUTO NGINX on GitHub](https://github.com/xPROMSx/3x-ui-auto-nginx)
- [Latest stable release](https://github.com/xPROMSx/3x-ui-auto-nginx/releases/latest)
- [Cascade in the project README](https://github.com/xPROMSx/3x-ui-auto-nginx/blob/main/README_EN.md#cascade)
- [Project discussions on Telegram](https://t.me/promsdev)
- [Report an issue](https://github.com/xPROMSx/3x-ui-auto-nginx/issues)

!!! note "Attribution and use of materials"
    **© 2026 xPROMSx contributors · 3X-UI AUTO NGINX**

    Our material may be copied and distributed under the GNU GPL-3.0-only license, provided the attribution and link to the original are retained.

    **Original source:** [https://sibman54.github.io/3x-ui-auto-nginx/guides/cascade/](https://xpromsx.github.io/3x-ui-auto-nginx/guides/cascade/)

    [Terms of use for project materials](../terms.md)
