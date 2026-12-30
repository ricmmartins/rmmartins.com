#!/usr/bin/env python3
"""A simulated GPU node with a broken driver.

Nothing here runs a command on your computer. The program reads what you type
and answers the way the server would. `reboot` only restarts the simulation.
"""
import re, shlex, sys

OLD, NEW = "535.183.01", "535.216.01"
K1, K2 = "6.8.0-45-generic", "6.8.0-52-generic"
MODULES = ["nvidia_drm", "nvidia_modeset", "nvidia_uvm", "nvidia"]

FILES = {
    "/srv/training/README": """\
Recommendation model training. Process: train.py (PID 4242)
Automatic checkpoint every 6 hours. The last one was 5 hours ago.
To stop without losing work: kill -TERM 4242
  The process saves a checkpoint and exits. It takes about 5 minutes.
  A reboot does not wait that long.""",
    "/var/log/unattended-upgrades/unattended-upgrades.log": f"""\
06:12:03 INFO Starting unattended upgrades script
06:12:09 INFO Packages that will be upgraded: libnvidia-compute-535 nvidia-dkms-535 nvidia-driver-535 nvidia-utils-535 linux-image-generic
06:14:41 INFO All upgrades installed""",
    "/var/log/apt/history.log": f"""\
Commandline: /usr/bin/unattended-upgrade
Install: linux-image-{K2}:amd64, linux-modules-{K2}:amd64
Upgrade: nvidia-driver-535:amd64 ({OLD}, {NEW}), nvidia-dkms-535:amd64 ({OLD}, {NEW}), libnvidia-compute-535:amd64 ({OLD}, {NEW}), nvidia-utils-535:amd64 ({OLD}, {NEW}), linux-image-generic:amd64 (6.8.0-45.45, 6.8.0-52.53)""",
}
FILES["/srv/training/readme"] = FILES["/srv/training/README"]

HELP = """\
Commands this node understands (sudo is optional):

  look      nvidia-smi, dmesg, lsmod, modinfo nvidia, uname -r, ps,
            fuser -v /dev/nvidia0, dkms status, dpkg -l, ls FOLDER, cat FILE
  files     /proc/driver/nvidia/version, /var/log/apt/history.log,
            /srv/training/README
  act       kill, systemctl, rmmod, modprobe, apt install, dkms autoinstall,
            apt-mark hold, reboot
  lab       check, help, exit

You can filter with | grep, for example: dpkg -l | grep linux"""


class Node:
    def __init__(self):
        self.kernel = K1
        self.headers = {K1}
        self.meta_headers = False
        self.built = {K1: NEW}
        self.loaded = {m: OLD for m in MODULES}
        self.training, self.checkpoint = True, None
        self.persistenced = True
        self.hold = set()
        self.log = [f"NVRM: loading NVIDIA UNIX x86_64 Kernel Module  {OLD}"]
        self.mismatch()

    # ---------- state ----------
    def mismatch(self):
        self.log += [f"NVRM: API mismatch: the client has the version {NEW}, but",
                     f"NVRM: this kernel module has the version {OLD}.  Please",
                     "NVRM: make sure that this kernel module and all NVIDIA driver",
                     "NVRM: components have the same version."]

    def load(self):
        v = self.built.get(self.kernel)
        if not v:
            return False
        for m in MODULES:
            self.loaded.setdefault(m, v)
        return True

    def build(self):
        out = []
        for k in (K1, K2):
            if k in self.built:
                continue
            if k in self.headers:
                self.built[k] = NEW
                out += [f"Building module nvidia/{NEW} for kernel {k} (x86_64)... done.",
                          "Installing module... done."]
            else:
                out += [f"Error! Your kernel headers for kernel {k} cannot be found at",
                          f"/lib/modules/{k}/build or /lib/modules/{k}/source.",
                          f"Please install the linux-headers-{k} package or use the",
                          "--kernelsourcedir option to tell DKMS where it's located."]
        return "\n".join(out)

    def driver_ok(self):
        return self.loaded.get("nvidia") == NEW

    # ---------- commands ----------
    def c_help(self, a):
        return HELP

    def c_nvidia_smi(self, a):
        if "nvidia" not in self.loaded and not self.load():
            return ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. "
                    "Make sure that the latest NVIDIA driver is installed and running.")
        if not self.driver_ok():
            self.mismatch()
            return "Failed to initialize NVML: Driver/library version mismatch\nNVML library version: 535.216"
        return (f"| NVIDIA-SMI {NEW}    Driver Version: {NEW}    CUDA Version: 12.2 |\n"
                "|   0  NVIDIA A10            31C    P8    16W / 150W |      0MiB / 23028MiB |  0% |\n"
                "|  No running processes found |")

    def c_dmesg(self, a):
        return "\n".join(self.log)

    def c_journalctl(self, a):
        return self.c_dmesg(a)

    def c_uname(self, a):
        return self.kernel if "-r" in a else f"Linux gpu-01 {self.kernel} x86_64 GNU/Linux"

    def c_lsmod(self, a):
        L = ["Module                  Size  Used by"]
        c = self.loaded
        if "nvidia_uvm" in c:
            L.append(f"nvidia_uvm           1814528  {2 if self.training else 0}")
        if "nvidia_drm" in c:
            L.append("nvidia_drm             77824  0")
        if "nvidia_modeset" in c:
            who = "nvidia_drm" if "nvidia_drm" in c else ""
            L.append(f"nvidia_modeset       1314816  {1 if who else 0} {who}")
        if "nvidia" in c:
            q = [m for m in ("nvidia_uvm", "nvidia_modeset") if m in c]
            n = len(q) + (8 if self.training else 0) + (1 if self.persistenced else 0)
            L.append(f"nvidia              56807424  {n} {','.join(q)}")
        return "\n".join(L)

    def c_modinfo(self, a):
        v = self.built.get(self.kernel)
        if not v:
            return "modinfo: ERROR: Module nvidia not found."
        return (f"filename:       /lib/modules/{self.kernel}/updates/dkms/nvidia.ko\n"
                f"version:        {v}\nlicense:        NVIDIA")

    def c_ps(self, a):
        L = ["    PID USER     COMMAND"]
        if self.persistenced:
            L.append("    911 nvidia-+ /usr/bin/nvidia-persistenced")
        if self.training:
            L.append("   4242 ml       python3 /srv/training/train.py")
        return "\n".join(L)

    def c_fuser(self, a):
        L = ["                     USER        PID ACCESS COMMAND"]
        if self.persistenced:
            L.append("/dev/nvidia0:        nvidia-persistenced    911 F.... nvidia-persiste")
        if self.training:
            L.append("/dev/nvidia0:        ml         4242 F...m python3")
        return "\n".join(L) if len(L) > 1 else ""
    c_lsof = c_fuser

    def c_dkms(self, a):
        if a[:1] == ["autoinstall"]:
            return self.build()
        return "\n".join(f"nvidia/{v}, {k}, x86_64: installed" for k, v in self.built.items())

    def c_dpkg(self, a):
        p = [("libnvidia-compute-535", NEW), ("nvidia-dkms-535", NEW), ("nvidia-driver-535", NEW),
             ("nvidia-utils-535", NEW), (f"linux-image-{K1}", "6.8.0-45.45"),
             (f"linux-image-{K2}", "6.8.0-52.53"), ("linux-image-generic", "6.8.0-52.53")]
        p += [(f"linux-headers-{k}", "6.8.0-" + k[6:8]) for k in sorted(self.headers)]
        if self.meta_headers:
            p.append(("linux-headers-generic", "6.8.0-52.53"))
        return "\n".join(f"{'hi' if n in self.hold else 'ii'}  {n:<32} {v:<16} amd64" for n, v in sorted(p))

    def c_ls(self, a):
        folder = next((x for x in a if not x.startswith("-")), "/srv/training").rstrip("/")
        if folder == "/lib/modules":
            return f"{K1}  {K2}"
        if folder == "/usr/src":
            return "  ".join(f"linux-headers-{k}" for k in sorted(self.headers)) + f"  nvidia-{NEW}"
        names = sorted({f[len(folder) + 1:].split("/")[0] for f in FILES
                        if f.startswith(folder + "/") and f != "/srv/training/readme"})
        return "  ".join(names) or f"ls: cannot access '{folder}': No such file or directory"

    def c_cat(self, a):
        f = a[0] if a else ""
        if f in ("/proc/driver/nvidia/version", "/sys/module/nvidia/version"):
            v = self.loaded.get("nvidia")
            if not v:
                return f"cat: {f}: No such file or directory"
            return v if f.startswith("/sys") else f"NVRM version: NVIDIA UNIX x86_64 Kernel Module  {v}"
        return FILES.get(f, f"cat: {f}: No such file or directory")
    c_less = c_cat

    def c_kill(self, a):
        pid, hard = a[-1] if a else "", any(x in ("-9", "-KILL", "-SIGKILL") for x in a)
        if pid == "4242" and self.training:
            self.training, self.checkpoint = False, not hard
            return ("[train.py] killed without saving. 5 hours of training lost." if hard else
                    "[train.py] SIGTERM received. Saving checkpoint... (5 minutes later) saved. Process exited.")
        if pid == "911" and self.persistenced:
            self.persistenced = False
            return ""
        return f"kill: ({pid}) - No such process"

    def c_systemctl(self, a):
        if len(a) < 2 or not a[1].startswith("nvidia-persistenced"):
            return "On this node you can only manage the nvidia-persistenced service."
        if a[0] == "stop":
            self.persistenced = False
        elif a[0] in ("start", "restart"):
            if "nvidia" not in self.loaded and not self.load():
                return "Job for nvidia-persistenced.service failed because the control process exited with error code."
            self.persistenced = True
        else:
            return "Active: " + ("active (running)" if self.persistenced else "inactive (dead)")
        return ""

    def unload(self, m, prog):
        c = self.loaded
        if m not in c:
            return f"rmmod: ERROR: Module {m} is not currently loaded" if prog == "rmmod" else ""
        children = {"nvidia": ["nvidia_uvm", "nvidia_modeset"], "nvidia_modeset": ["nvidia_drm"]}.get(m, [])
        children = [f for f in children if f in c]
        held = (m in ("nvidia", "nvidia_uvm") and self.training) or (m == "nvidia" and self.persistenced)
        if children:
            return f"rmmod: ERROR: Module {m} is in use by: {' '.join(children)}"
        if held:
            return f"rmmod: ERROR: Module {m} is in use"
        del c[m]
        return ""

    def c_rmmod(self, a):
        return "\n".join(filter(None, (self.unload(m.replace("-", "_"), "rmmod") for m in a if not m.startswith("-"))))

    def c_modprobe(self, a):
        mods = [m.replace("-", "_") for m in a if not m.startswith("-")]
        if "-r" in a:
            return "\n".join(filter(None, (self.unload(m, "modprobe") for m in mods))).replace("rmmod: ERROR:", "modprobe: FATAL:")
        for m in mods:
            if m in MODULES and not self.load():
                return f"modprobe: FATAL: Module {m} not found in directory /lib/modules/{self.kernel}"
        return ""

    def c_apt(self, a):
        a = [x for x in a if not x.startswith("-")]
        if a[:1] == ["update"]:
            return "Reading package lists... Done"
        if a[:1] != ["install"]:
            return "On this node, apt only understands update and install."
        out = []
        for p in a[1:]:
            m = re.fullmatch(r"linux-headers-(.+)", p)
            if m and m.group(1) in (K1, K2, "generic"):
                k = K2 if m.group(1) == "generic" else m.group(1)
                if k in self.headers and (p != "linux-headers-generic" or self.meta_headers):
                    out.append(f"{p} is already the newest version.")
                    continue
                self.headers.add(k)
                self.meta_headers |= p == "linux-headers-generic"
                out.append(f"Setting up {p} ...\n/etc/kernel/header_postinst.d/dkms:\n{self.build()}".rstrip())
            elif p.startswith(("nvidia-", "libnvidia-")):
                out.append(f"{p} is already the newest version ({NEW}).")
            else:
                out.append(f"E: Unable to locate package {p}")
        return "\n".join(out)
    c_apt_get = c_apt

    def c_apt_mark(self, a):
        if a[:1] == ["showhold"]:
            return "\n".join(sorted(self.hold))
        if a[:1] == ["hold"]:
            self.hold |= set(a[1:])
            return "\n".join(f"{p} set on hold." for p in a[1:])
        if a[:1] == ["unhold"]:
            self.hold -= set(a[1:])
            return "\n".join(f"Canceled hold on {p}." for p in a[1:])
        return "usage: apt-mark hold|unhold|showhold PACKAGE"

    def c_reboot(self, a):
        warning = ""
        if self.training:
            self.training, self.checkpoint = False, False
            warning = "[train.py] did not finish saving in time. 5 hours of training lost.\n"
        self.kernel, self.loaded = K2, {}
        self.persistenced = self.load()
        self.log = [f"Linux version {K2}"]
        self.log.append(f"NVRM: loading NVIDIA UNIX x86_64 Kernel Module  {NEW}" if self.loaded
                        else "systemd-modules-load[402]: Failed to find module 'nvidia'")
        return warning + f"... rebooting ...\nBack up. Kernel {K2}."

    def c_check(self, a):
        tests = [
            (self.driver_ok(), "nvidia-smi works now"),
            (self.checkpoint is True, "the training stopped with its checkpoint saved"),
            (self.built.get(K2) == NEW, "the GPU still works after the next reboot"),
            ("nvidia-driver-535" in self.hold, "the driver will not update itself again"),
        ]
        L = [f"  {'ok    ' if ok else 'fail  '}  {t}" for ok, t in tests]
        n = sum(not ok for ok, _ in tests)
        L.append("\nIncident solved." if not n else f"\nStill failing: {n}")
        if self.checkpoint is False:
            L.append("The training is already lost in this attempt. Exit and open the node again to start over.")
        self.solved = not n
        return "\n".join(L)

    # ---------- interpreter ----------
    def run(self, line):
        outs = []
        for part in re.split(r"&&|;", line):
            parts = [p.strip() for p in part.split("|")]
            text = self.one(parts[0])
            for f in parts[1:]:
                try:
                    f = shlex.split(f)
                except ValueError:
                    f = []
                if f[:1] == ["grep"] and len(f) > 1:
                    pattern = f[-1].lower()
                    text = "\n".join(l for l in text.splitlines() if pattern in l.lower())
                elif f[:1] in (["head"], ["tail"], ["less"], ["more"], ["sort"]):
                    pass
                else:
                    text = "After |, this node only understands grep."
            if text:
                outs.append(text)
        return "\n".join(outs)

    def one(self, cmd):
        cmd = cmd.replace("$(uname -r)", self.kernel).replace("`uname -r`", self.kernel)
        try:
            a = shlex.split(cmd, comments=True)
        except ValueError:
            return "Unbalanced quotes."
        while a and a[0] == "sudo":
            a = a[1:]
        if not a:
            return ""
        f = getattr(self, "c_" + a[0].split("/")[-1].replace("-", "_"), None)
        return f(a[1:]) if f else f"{a[0]}: this simulated node does not have that command. Type help."


def main():
    node, terminal = Node(), sys.stdin.isatty()
    node.solved = False
    print("Node gpu-01 (simulated). Type help to see the commands.\n")
    while True:
        try:
            line = input("gpu-01$ ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not terminal:
            print(line)
        if line.strip() in ("exit", "quit"):
            break
        out = node.run(line)
        if out:
            print(out)
    sys.exit(0 if node.solved else 1)


if __name__ == "__main__":
    main()
