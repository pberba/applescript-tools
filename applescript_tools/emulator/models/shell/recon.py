"""Default answers for host profiling: the commands scripts run to learn
about the machine (`sysctl`, `ioreg`, `system_profiler`, `ps`, `ifconfig`, …)
and public-IP lookups. Every answer comes from the emulator's profile (see
answers.DEFAULT_PROFILE), which describes an ordinary physical Mac, so VM
and sandbox checks see nothing unusual. Override any of them with an
answers-file rule, or turn them all into questions with --no-defaults.

Nothing is executed: these only format profile values.
"""

from __future__ import annotations

import datetime as _dt
import json
import re

from applescript_tools.emulator.core.values import EmulatorSignal
from applescript_tools.emulator.models.shell.common import ShellResult, Unhandled

# commands answered from the profile: --no-defaults makes them questions
PROFILE_COMMANDS = {
    "whoami", "id", "groups", "hostname", "scutil", "sw_vers", "uname", "sysctl", "ioreg", "system_profiler",
    "defaults", "locale", "csrutil", "spctl", "ps", "pgrep", "ifconfig", "networksetup", "who", "dscl", "df",
    "which",
}

# where `which` finds the programs a stock macOS has
SYSTEM_PROGRAMS = {
    "/bin": "bash cat chmod cp date df echo hostname kill ls mkdir mv ps pwd rm rmdir sh sleep test zsh",
    "/sbin": "ifconfig md5 mount ping",
    "/usr/sbin": "chown ioreg networksetup scutil spctl sysctl system_profiler",
    "/usr/bin": "awk base64 caffeinate csrutil curl cut defaults ditto dscl file find grep groups head id killall "
                "locale mdfind mktemp nohup open osascript pbcopy pbpaste perl pgrep pkill plutil python3 rev ruby "
                "sed shasum sort sqlite3 sw_vers tail tar tr uname uniq unzip uuidgen wc who whoami xattr xxd zip",
}
_PROGRAM_DIRS = {name: d for d, names in SYSTEM_PROGRAMS.items() for name in names.split()}

class Unknown(EmulatorSignal):
    """This variant of the command isn't modelled: ask instead."""


class ReconCommands:
    """Mixed into MiniShell: `self.profile`, `self.emu`, `self.vfs`, `self.ctx`."""

    def _p(self, key):
        return self.profile[key]

    # ---- sysctl -----------------------------------------------------------

    def _sysctl_values(self) -> dict:
        """[sysctl] of default_mac.toml (and the answers file), with
        {profile} values filled in."""
        p = self.profile
        boot = _dt.datetime.fromisoformat(p["boot_time"])
        arm = p["arch"] == "arm64"
        fields = dict(p, memsize=p["memory_mb"] * 1024 * 1024,
                      boot_secs=int(boot.replace(tzinfo=_dt.timezone.utc).timestamp()),
                      boot_ctime=boot.strftime("%a %b %d %H:%M:%S %Y"), arm64=int(arm), x86_64=int(not arm))
        out = {}
        for name, value in self.emu.answers.sysctl.items():
            try:
                out[name] = str(value).format(**fields)
            except (KeyError, IndexError, ValueError):
                out[name] = str(value)
        return out

    def cmd_sysctl(self, args, stdin):
        names = [a for a in args if not a.startswith("-")]
        values = self._sysctl_values()
        if not names or any(n not in values for n in names):
            raise Unknown("sysctl " + " ".join(args))
        bare = any(a.startswith("-") and "n" in a for a in args)
        return self._profile_result("".join(f"{values[n]}\n" if bare else f"{n}: {values[n]}\n" for n in names))

    # ---- ioreg / system_profiler ---------------------------------------------

    def cmd_ioreg(self, args, stdin):
        p = self.profile
        key = args[args.index("-k") + 1] if "-k" in args and args.index("-k") + 1 < len(args) else ""
        if key.startswith("IOPlatform"):
            # `ioreg -k IOPlatformSerialNumber`: the matching entry inside the tree,
            # its property lines prefixed with the tree's `|`
            return self._profile_result(
                "+-o Root  <class IORegistryEntry, id 0x100000100, retain 31>\n"
                "  +-o J413AP  <class IOPlatformExpertDevice, id 0x100000110, registered, matched, active, busy 0>\n"
                "    | {\n"
                f'    |   "IOPlatformSerialNumber" = "{p["serial"]}"\n'
                f'    |   "IOPlatformUUID" = "{p["hardware_uuid"]}"\n'
                "    | }\n"
            )
        if "IOPlatformExpertDevice" not in args and not ("-l" in args):
            raise Unknown("ioreg " + " ".join(args))
        return self._profile_result(
            f'+-o J413AP  <class IOPlatformExpertDevice, id 0x100000110, registered, matched, active, busy 0>\n'
            f'    {{\n'
            f'      "IOPlatformSerialNumber" = "{p["serial"]}"\n'
            f'      "IOPlatformUUID" = "{p["hardware_uuid"]}"\n'
            f'      "manufacturer" = <"Apple Inc.">\n'
            f'      "model" = <"{p["hw_model"]}">\n'
            f'      "product-name" = <"{p["model_name"]}">\n'
            f'      "target-type" = <"J413">\n'
            f'    }}\n'
        )

    def cmd_system_profiler(self, args, stdin):
        p = self.profile
        types = [a for a in args if a.startswith("SP")]
        if not types:
            raise Unknown("system_profiler " + " ".join(args))
        if "-json" in args:
            return self._system_profiler_json(types)
        out = []
        for t in types:
            if t == "SPHardwareDataType":
                out.append(
                    "Hardware:\n\n    Hardware Overview:\n\n"
                    f"      Model Name: {p['model_name']}\n      Model Identifier: {p['hw_model']}\n"
                    f"      Chip: {p['chip']}\n      Total Number of Cores: {p['cpu_cores']}\n"
                    f"      Memory: {p['memory_mb'] // 1024} GB\n"
                    f"      Serial Number (system): {p['serial']}\n      Hardware UUID: {p['hardware_uuid']}\n"
                )
            elif t == "SPSoftwareDataType":
                out.append(
                    "Software:\n\n    System Software Overview:\n\n"
                    f"      System Version: macOS {p['os_version']} ({p['build_version']})\n"
                    "      Kernel Version: Darwin 24.1.0\n"
                    f"      Computer Name: {p['computer_name']}\n"
                    f"      User Name: {p['long_user']} ({p['user']})\n"
                    "      System Integrity Protection: Enabled\n"
                )
            elif t == "SPApplicationsDataType":
                lines = ["Applications:\n"]
                for app in p["applications"]:
                    name = app[:-4] if app.endswith(".app") else app
                    lines.append(f"    {name}:\n\n      Location: /Applications/{app}\n")
                out.append("\n".join(lines))
            elif t == "SPDisplaysDataType":
                out.append(f"Graphics/Displays:\n\n    {p['chip']}:\n\n      Chipset Model: {p['chip']}\n"
                           "      Type: GPU\n      Bus: Built-In\n      Vendor: Apple (0x106b)\n")
            elif t == "SPUSBDataType":
                out.append("USB:\n\n    USB 3.1 Bus:\n\n      Host Controller Driver: AppleT8112USBXHCI\n")
            else:
                raise Unknown("system_profiler " + t)
        return self._profile_result("\n".join(out))

    def _system_profiler_json(self, types):
        """`system_profiler -json`: the same facts, in the JSON form."""

        p = self.profile
        mem = p["memory_mb"] // 1024
        known = {
            "SPHardwareDataType": [{
                "_name": "hardware_overview", "activation_lock_status": "activation_lock_disabled",
                "boot_rom_version": "11881.41.5", "chip_type": p["chip"], "machine_model": p["hw_model"],
                "machine_name": p["model_name"], "model_number": "Z15S000CMLL/A",
                "number_processors": f"proc {p['cpu_cores']}:4:4", "os_loader_version": "11881.41.5",
                "physical_memory": f"{mem} GB", "platform_UUID": p["hardware_uuid"],
                "provisioning_UDID": p["hardware_uuid"], "serial_number": p["serial"],
            }],
            "SPSoftwareDataType": [{
                "_name": "os_overview", "boot_mode": "normal_boot", "boot_volume": p["boot_volume"],
                "kernel_version": "Darwin 24.1.0", "local_host_name": p["computer_name"],
                "os_version": f"macOS {p['os_version']} ({p['build_version']})", "secure_vm": "secure_vm_enabled",
                "system_integrity": "integrity_enabled", "uptime": "up 0:1:30:0",
                "user_name": f"{p['long_user']} ({p['user']})",
            }],
            "SPNetworkDataType": [{
                "_name": "Wi-Fi", "hardware": "AirPort", "interface": "en0", "ip_address": [p["ip"]],
                "type": "AirPort", "Ethernet": {"MAC Address": p["mac"]},
                "IPv4": {"Addresses": [p["ip"]], "ConfigMethod": "DHCP", "InterfaceName": "en0"},
            }],
            "SPStorageDataType": [{
                "_name": p["boot_volume"], "file_system": "APFS", "free_space_in_bytes": 255550554112,
                "mount_point": "/", "size_in_bytes": 494384795648, "writable": "no",
            }],
            "SPDisplaysDataType": [{
                "_name": p["chip"], "sppci_bus": "spdisplays_builtin", "sppci_cores": str(p["cpu_cores"]),
                "sppci_device_type": "spdisplays_gpu", "sppci_model": p["chip"], "spdisplays_vendor": "sppci_vendor_Apple",
                "spdisplays_ndrvs": [{"_name": "Color LCD", "spdisplays_main": "spdisplays_yes",
                                      "spdisplays_display_type": "spdisplays_built-in-liquid-retina"}],
            }],
            "SPApplicationsDataType": [
                {"_name": app[:-4] if app.endswith(".app") else app, "path": f"/Applications/{app}"}
                for app in p["applications"]
            ],
        }
        if any(t not in known for t in types):
            raise Unknown("system_profiler " + " ".join(types))
        return self._profile_result(json.dumps({t: known[t] for t in types}, indent=2) + "\n")

    # ---- locale, security, users -----------------------------------------------

    def cmd_defaults(self, args, stdin):
        p = self.profile
        key = args[-1] if args else ""
        if args[:1] == ["read"] and key == "AppleLocale":
            return self._profile_result(p["locale"] + "\n")
        if args[:1] == ["read"] and key == "AppleLanguages":
            body = ",\n".join(f'    "{x}"' for x in p["languages"])
            return self._profile_result(f"(\n{body}\n)\n")
        raise Unknown("defaults " + " ".join(args))

    def cmd_locale(self, args, stdin):
        lang = self.profile["locale"] + ".UTF-8"
        names = ["LANG", "LC_COLLATE", "LC_CTYPE", "LC_MESSAGES", "LC_MONETARY", "LC_NUMERIC", "LC_TIME", "LC_ALL"]
        return self._profile_result("".join(f'{n}="{lang}"\n' if n != "LC_ALL" else "LC_ALL=\n" for n in names))

    def cmd_csrutil(self, args, stdin):
        if args[:1] != ["status"]:
            raise Unknown("csrutil " + " ".join(args))
        return self._profile_result("System Integrity Protection status: enabled.\n")

    def cmd_spctl(self, args, stdin):
        if "--status" not in args:
            raise Unknown("spctl " + " ".join(args))
        return self._profile_result("assessments enabled\n")

    def cmd_dscl(self, args, stdin):
        if args[:3] == [".", "-list", "/Users"]:
            hidden = ["_spotlight", "_windowserver", "daemon", "nobody", "root"]
            return self._profile_result("".join(f"{u}\n" for u in sorted(hidden + self.profile["users"])))
        raise Unknown("dscl " + " ".join(args))

    def cmd_which(self, args, stdin):
        names = [a for a in args if not a.startswith("-")]
        if not names or any(n not in _PROGRAM_DIRS for n in names):
            raise Unknown()  # a program a stock Mac doesn't have: ask
        return self._profile_result("".join(f"{_PROGRAM_DIRS[n]}/{n}\n" for n in names))

    def cmd_groups(self, args, stdin):
        return self._profile_result("staff everyone localaccounts _appserverusr admin _appserveradm\n")

    def cmd_who(self, args, stdin):
        return self._profile_result(f"{self.profile['user']}  console  Jan  5 08:01\n")

    def cmd_ps(self, args, stdin):
        user = self.profile["user"]
        lines = ["USER               PID  %CPU %MEM COMMAND"]
        for i, proc in enumerate(self.profile["processes"]):
            path = f"/Applications/{proc}.app/Contents/MacOS/{proc}" if f"{proc}.app" in self.profile[
                "applications"] else f"/System/Library/CoreServices/{proc}.app/Contents/MacOS/{proc}"
            lines.append(f"{user:<16} {300 + i:5d}   0.0  0.1 {path}")
        return self._profile_result("\n".join(lines) + "\n")

    def cmd_df(self, args, stdin):
        return self._profile_result(
            "Filesystem     Size   Used  Avail Capacity  Mounted on\n"
            "/dev/disk3s1  460Gi  210Gi  238Gi    47%    /\n"
        )

    # ---- network -----------------------------------------------------------------

    def cmd_ifconfig(self, args, stdin):
        p = self.profile
        return self._profile_result(
            "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n\tinet 127.0.0.1 netmask 0xff000000\n"
            "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
            f"\tether {p['mac']}\n\tinet {p['ip']} netmask 0xffffff00 broadcast 192.0.2.255\n\tstatus: active\n"
        )

    def cmd_networksetup(self, args, stdin):
        p = self.profile
        if "-listallhardwareports" in args:
            return self._profile_result(f"\nHardware Port: Wi-Fi\nDevice: en0\nEthernet Address: {p['mac']}\n")
        raise Unknown("networksetup " + " ".join(args))

    # ---- identity (whoami, hostname, sw_vers, …) and processes ----------------------

    def cmd_pgrep(self, args, stdin):
        """Process lookups, answered from the profile's process list."""
        names = [a for a in args if not a.startswith("-")]
        if not names:
            raise Unhandled("pgrep")
        rx = re.compile(names[0], re.I if "-i" in args else 0)
        hits = [p for p in self.profile["processes"] if rx.search(p)]
        self.emu.event("process_query", pattern=names[0], found=hits, via="pgrep")
        return ShellResult("".join(f"{100 + i}\n" for i, _ in enumerate(hits)), 0 if hits else 1)

    def cmd_whoami(self, args, stdin):
        return ShellResult(self.profile["user"] + "\n")

    def cmd_id(self, args, stdin):
        if "-un" in args or ("-u" in args and "-n" in args):
            return ShellResult(self.profile["user"] + "\n")
        if "-u" in args:
            return ShellResult(f"{self.profile['uid']}\n")
        raise Unhandled("id " + " ".join(args))

    def cmd_hostname(self, args, stdin):
        return ShellResult(self.profile["hostname"] + "\n")

    def cmd_scutil(self, args, stdin):
        if args[:1] == ["--get"] and len(args) > 1:
            key = args[1]
            value = {"ComputerName": self.profile["computer_name"], "LocalHostName": self.profile["hostname"],
                     "HostName": self.profile["hostname"]}.get(key)
            if value is not None:
                return ShellResult(value + "\n")
        raise Unhandled("scutil " + " ".join(args))

    def cmd_sw_vers(self, args, stdin):
        if "-productVersion" in args:
            return ShellResult(self.profile["os_version"] + "\n")
        if "-buildVersion" in args:
            return ShellResult(self.profile["build_version"] + "\n")
        return ShellResult(
            f"ProductName:\t\tmacOS\nProductVersion:\t\t{self.profile['os_version']}\n"
            f"BuildVersion:\t\t{self.profile['build_version']}\n"
        )

    def cmd_uname(self, args, stdin):
        if "-m" in args or "-p" in args:
            return ShellResult(self.profile["arch"] + "\n")
        if "-a" in args:
            return ShellResult(f"Darwin {self.profile['hostname']} 24.1.0 Darwin Kernel {self.profile['arch']}\n")
        return ShellResult("Darwin\n")

    # ---- helpers -------------------------------------------------------------------

    def cmd_ls(self, args, stdin):
        """Directory listings of the virtual disk (which holds the profile's
        /Applications)."""
        paths = [a for a in args if not a.startswith("-")] or ["."]
        out = []
        for p in paths:
            path = self.vfs.norm(p if p != "." else "/")
            found, assumed = self.vfs.probe(path)
            if not found:
                if not self.ctx.probe:
                    self.emu.event("list_folder", path=path, via="ls", found=False)
                raise Unknown("ls " + p)
            if path.rstrip("/") in self.vfs.files:
                names = [p]
            else:
                names, listed_assumed = self.vfs.list_probed(path)
                assumed = assumed or listed_assumed
            if not self.ctx.probe:
                self.emu.event("list_folder", path=path, via="ls", found=True, entries=names[:50],
                               assumed=assumed or None)
            if "-a" not in args and "-A" not in args:
                names = [n for n in names if not n.startswith(".")]
            out.extend(names)
        return self.__class__._plain("".join(n + "\n" for n in out))

    @staticmethod
    def _plain(text):
        from applescript_tools.emulator.models.shell.minishell import ShellResult

        return ShellResult(text)

    def _profile_result(self, text):
        return ShellResult(text)
