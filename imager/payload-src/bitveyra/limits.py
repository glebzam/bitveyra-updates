"""Kernel-side limits for one game: system call filter, memory, processes, disk.

The namespaces in sandbox.py decide which files a game can see. This module
reduces what it can ask from the kernel and how much of the console it can use.
"""
from __future__ import annotations
import errno
import os
import platform
import stat
import struct
import sys

# Not needed by games: administration, tracing, keyrings, namespaces and kernel
# interfaces with a long history of privilege escalation bugs.
# Name: (aarch64 number, x86_64 number)
DENIED = {
    "add_key":(217,248), "request_key":(218,249), "keyctl":(219,250), "ptrace":(117,101),
    "process_vm_readv":(270,310), "process_vm_writev":(271,311), "pidfd_getfd":(438,438),
    "kcmp":(272,312), "bpf":(280,321), "perf_event_open":(241,298), "userfaultfd":(282,323),
    "io_uring_setup":(425,425), "io_uring_enter":(426,426), "io_uring_register":(427,427),
    "mount":(40,165), "umount2":(39,166), "pivot_root":(41,155), "chroot":(51,161),
    "open_tree":(428,428), "move_mount":(429,429), "fsopen":(430,430), "fsconfig":(431,431),
    "fsmount":(432,432), "fspick":(433,433), "mount_setattr":(442,442), "setns":(268,308),
    "unshare":(97,272), "init_module":(105,175), "finit_module":(273,313), "delete_module":(106,176),
    "kexec_load":(104,246), "kexec_file_load":(294,320), "open_by_handle_at":(265,304),
    "name_to_handle_at":(264,303), "swapon":(224,167), "swapoff":(225,168), "reboot":(142,169),
    "acct":(89,163), "quotactl":(60,179), "quotactl_fd":(443,443), "syslog":(116,103),
    "clock_settime":(112,227), "settimeofday":(170,164), "clock_adjtime":(266,305), "adjtimex":(171,159),
    "sethostname":(161,170), "setdomainname":(162,171), "lookup_dcookie":(18,212),
    "move_pages":(239,279), "migrate_pages":(238,256), "mbind":(235,237), "fanotify_init":(262,300),
    "vhangup":(58,153),
}
# Name: (column above, AUDIT_ARCH, socket, ioctl)
ARCHES = {"aarch64":(0,0xC00000B7,198,29), "x86_64":(1,0xC000003E,41,16)}
SOCKETS = (1,2,10,16)              # AF_UNIX, AF_INET, AF_INET6, AF_NETLINK
TERMINAL = (0x5412,0x541C)         # TIOCSTI, TIOCLINUX: typing into a terminal

LOAD, EQUAL, AT_LEAST, RETURN = 0x20, 0x15, 0x35, 0x06
ALLOW, KILL, ERROR = 0x7FFF0000, 0x80000000, 0x00050000

def seccomp_filter(machine=None):
    """Classic BPF program for bwrap --seccomp. None on an unknown architecture."""
    machine=machine or platform.machine()
    if machine not in ARCHES or sys.maxsize<2**32 or sys.byteorder!="little":
        return None
    column,arch,socket,ioctl=ARCHES[machine]
    code=[]
    def op(kind,value,yes=0,no=0):code.append(struct.pack("=HBBI",kind,yes,no,value))
    def deny(value,error=errno.EPERM):
        op(EQUAL,value,0,1);op(RETURN,ERROR|error)
    # 32-bit programs use other numbers, so they must not bypass the list.
    op(LOAD,4);op(EQUAL,arch,1,0);op(RETURN,KILL)
    op(LOAD,0)
    if machine=="x86_64":
        op(AT_LEAST,0x40000000,0,1);op(RETURN,ERROR|errno.EPERM)
    for numbers in DENIED.values():deny(numbers[column])
    op(EQUAL,socket,0,len(SOCKETS)*2+2)
    op(LOAD,16)                    # socket(family, ...)
    for family in SOCKETS:op(EQUAL,family,0,1);op(RETURN,ALLOW)
    op(RETURN,ERROR|errno.EAFNOSUPPORT)
    op(EQUAL,ioctl,0,len(TERMINAL)*2+1)
    op(LOAD,24)                    # ioctl(fd, request, ...), the kernel reads 32 bits
    for request in TERMINAL:deny(request)
    op(RETURN,ALLOW)
    return b"".join(code)

def filter_descriptor(program):
    """An anonymous in-memory file that bwrap reads before starting the game."""
    fd=os.memfd_create("bitveyra-seccomp",os.MFD_CLOEXEC)
    try:
        with os.fdopen(os.dup(fd),"wb") as f:f.write(program)
        os.lseek(fd,0,os.SEEK_SET)
        return fd
    except BaseException:
        os.close(fd);raise

MIB = 1024*1024
FILE_LIMIT = 256*MIB
PROCESS_LIMIT = 512
# Runs in a short-lived child that then becomes the sandbox, because changing
# limits between fork and exec is not safe in a program with threads.
# If memory runs out, the kernel stops the game and not the console menu.
WRAPPER = """
import os,resource,sys
with open('/proc/self/oom_score_adj','w') as f:f.write('1000')
for name,value in zip(('CORE','DATA','FSIZE','NPROC'),sys.argv[1:5]):
    kind=getattr(resource,'RLIMIT_'+name);hard=resource.getrlimit(kind)[1];value=int(value)
    if hard!=resource.RLIM_INFINITY:value=min(value,hard)
    resource.setrlimit(kind,(value,value))
os.execv(sys.argv[5],sys.argv[5:])
"""

def memory_limit():
    """Three quarters of the memory, so that one process cannot take all of it."""
    return max(512*MIB,os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES")*3//4)

def limited(python,command):
    values=(0,memory_limit(),FILE_LIMIT,PROCESS_LIMIT)
    return [python,"-I","-S","-B","-c",WRAPPER,*map(str,values),*command]

def usage(directories,max_entries):
    """Size and number of files. Never follows links created by a game."""
    size=entries=0;pending=list(directories)
    while pending:
        try:
            with os.scandir(pending.pop()) as items:
                for item in items:
                    entries+=1
                    if entries>max_entries:return size,entries
                    try:s=item.stat(follow_symlinks=False)
                    except OSError:continue
                    if stat.S_ISDIR(s.st_mode):pending.append(item.path)
                    else:size+=s.st_blocks*512
        except OSError:continue
    return size,entries

class SaveQuota:
    """Stops a game that fills the memory card through its save folders."""
    GROWTH=512*MIB
    ENTRIES=5000
    def __init__(self,directories):
        self.directories=list(directories)
        self.size,self.entries=usage(self.directories,10*self.ENTRIES)
    def exceeded(self):
        size,entries=usage(self.directories,self.entries+self.ENTRIES)
        return size>self.size+self.GROWTH or entries>self.entries+self.ENTRIES
