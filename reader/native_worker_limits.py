"""OS-specific worker resource controls, separate from PDF algorithms.

Not a security sandbox. Guard installation failure must terminate the worker
before it reads any source bytes. The parent also enforces a wall timeout.
"""
import sys

SUPPORTED_PLATFORMS=("linux","darwin","win32")
_JOB_HANDLE=None
_DARWIN_RSS_BUDGET=None


def supported_platform():
    return sys.platform in SUPPORTED_PLATFORMS


def _posix(memory,cpu,output):
    import resource
    limits=((resource.RLIMIT_AS,memory),(resource.RLIMIT_CPU,cpu),
            (resource.RLIMIT_FSIZE,output),(resource.RLIMIT_CORE,0))
    for kind,value in limits:
        resource.setrlimit(kind,(value,value))
        if resource.getrlimit(kind)!=(value,value):
            raise RuntimeError("Worker resource limit not installed")


def _darwin_virtual_bytes():
    """Current task virtual size from the public Darwin libproc interface."""
    import ctypes as c
    import os

    class TaskInfo(c.Structure):
        _fields_=[("virtual_size",c.c_uint64),("resident_size",c.c_uint64),
                  ("total_user",c.c_uint64),("total_system",c.c_uint64),
                  ("threads_user",c.c_uint64),("threads_system",c.c_uint64),
                  ("policy",c.c_int32),("faults",c.c_int32),("pageins",c.c_int32),
                  ("cow_faults",c.c_int32),("messages_sent",c.c_int32),
                  ("messages_received",c.c_int32),("syscalls_mach",c.c_int32),
                  ("syscalls_unix",c.c_int32),("csw",c.c_int32),
                  ("threadnum",c.c_int32),("numrunning",c.c_int32),("priority",c.c_int32)]

    lib=c.CDLL("/usr/lib/libproc.dylib",use_errno=True)
    proc=lib.proc_pidinfo
    proc.argtypes=[c.c_int,c.c_int,c.c_uint64,c.c_void_p,c.c_int]
    proc.restype=c.c_int
    info=TaskInfo()
    # PROC_PIDTASKINFO is 4. Require the full public ABI structure.
    size=proc(os.getpid(),4,0,c.byref(info),c.sizeof(info))
    if size!=c.sizeof(info) or not 0<info.resident_size<=info.virtual_size:
        raise RuntimeError(f"Darwin virtual size measurement failed: bytes={size}, errno={c.get_errno()}")
    return int(info.virtual_size)


def _darwin(memory,cpu,output):
    """Kernel-enforced additional VM budget after macOS worker startup.

    Darwin rejects an absolute address-space cap below current usage.
    Do not raise inherited limits or fall back to an unbounded worker.
    """
    import resource
    global _DARWIN_RSS_BUDGET
    # Install the non-memory protections before querying the VM baseline.
    def tighten(kind,value,label):
        old=resource.getrlimit(kind)
        effective=min([value]+[n for n in old if n!=resource.RLIM_INFINITY])
        if effective<0:
            raise RuntimeError(f"Invalid inherited Darwin {label} limit: {old}")
        try:
            resource.setrlimit(kind,(effective,effective))
        except (OSError,ValueError) as exc:
            raise RuntimeError(f"Darwin {label} limit failed: inherited={old}, requested={value}, effective={effective}") from exc
        if resource.getrlimit(kind)!=(effective,effective):
            raise RuntimeError(f"Darwin {label} limit readback mismatch")
        return effective

    tighten(resource.RLIMIT_CPU,cpu,"CPU")
    tighten(resource.RLIMIT_FSIZE,output,"FSIZE")
    tighten(resource.RLIMIT_CORE,0,"CORE")
    baseline=_darwin_virtual_bytes()
    target=baseline+memory
    print(f"Darwin VM baseline={baseline}, growth_budget={memory}, requested_AS={target}",
          file=sys.stderr,flush=True)
    effective=tighten(resource.RLIMIT_AS,target,"AS")
    if effective<=baseline:
        raise RuntimeError(f"Darwin inherited address-space limit leaves no VM growth budget: {effective} <= {baseline}")
    _DARWIN_RSS_BUDGET=memory
    print(f"Darwin AS effective={effective}",file=sys.stderr,flush=True)


def _windows(memory,cpu):
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_=[("PerProcessUserTimeLimit",c.c_longlong),("PerJobUserTimeLimit",c.c_longlong),
                  ("LimitFlags",w.DWORD),("MinimumWorkingSetSize",c.c_size_t),
                  ("MaximumWorkingSetSize",c.c_size_t),("ActiveProcessLimit",w.DWORD),
                  ("Affinity",c.c_size_t),("PriorityClass",w.DWORD),("SchedulingClass",w.DWORD)]

    class IO(c.Structure):
        _fields_=[(name,c.c_ulonglong) for name in (
            "ReadOperationCount","WriteOperationCount","OtherOperationCount",
            "ReadTransferCount","WriteTransferCount","OtherTransferCount")]

    class Extended(c.Structure):
        _fields_=[("BasicLimitInformation",Basic),("IoInfo",IO),
                  ("ProcessMemoryLimit",c.c_size_t),("JobMemoryLimit",c.c_size_t),
                  ("PeakProcessMemoryUsed",c.c_size_t),("PeakJobMemoryUsed",c.c_size_t)]

    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR]
    k.CreateJobObjectW.restype=w.HANDLE
    k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
    k.SetInformationJobObject.restype=w.BOOL
    k.QueryInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
    k.QueryInformationJobObject.restype=w.BOOL
    k.GetCurrentProcess.argtypes=[]
    k.GetCurrentProcess.restype=w.HANDLE
    k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
    k.AssignProcessToJobObject.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE]
    k.CloseHandle.restype=w.BOOL
    job=k.CreateJobObjectW(None,None)
    if not job:
        raise c.WinError(c.get_last_error())
    config=Extended()
    # JOB_OBJECT_LIMIT_PROCESS_TIME | PROCESS_MEMORY | KILL_ON_JOB_CLOSE
    flags=0x00000002|0x00000100|0x00002000
    config.BasicLimitInformation.LimitFlags=flags
    config.BasicLimitInformation.PerProcessUserTimeLimit=cpu*10_000_000
    config.ProcessMemoryLimit=memory
    assigned=False
    try:
        if not k.SetInformationJobObject(job,9,c.byref(config),c.sizeof(config)):
            raise c.WinError(c.get_last_error())
        check=Extended()
        if not k.QueryInformationJobObject(job,9,c.byref(check),c.sizeof(check),None):
            raise c.WinError(c.get_last_error())
        if ((check.BasicLimitInformation.LimitFlags & flags)!=flags or
            check.BasicLimitInformation.PerProcessUserTimeLimit!=cpu*10_000_000 or
            check.ProcessMemoryLimit!=memory):
            raise RuntimeError("Job resource limit not installed")
        if not k.AssignProcessToJobObject(job,k.GetCurrentProcess()):
            raise c.WinError(c.get_last_error())
        assigned=True
        # Own the handle for the lifetime of the worker. Closing it early
        # would terminate this process because KILL_ON_JOB_CLOSE is enabled.
        global _JOB_HANDLE
        _JOB_HANDLE=job
    finally:
        if not assigned:
            k.CloseHandle(job)


def install_limits(memory,cpu,output):
    if any(type(v) is not int or v<=0 for v in (memory,cpu,output)):
        raise ValueError("Invalid worker limits")
    if sys.platform=="linux":
        _posix(memory,cpu,output)
    elif sys.platform=="darwin":
        _darwin(memory,cpu,output)
    elif sys.platform=="win32":
        _windows(memory,cpu)
    else:
        raise RuntimeError("Unsupported worker platform")


def write_record(record_json,max_output):
    """Byte-bound UTF-8 output, independent of console encoding/newline mode."""
    data=record_json.encode("utf-8",errors="strict")
    if len(data)>max_output:
        raise ValueError("Worker output limit")
    if _DARWIN_RSS_BUDGET is not None:
        import resource
        # ru_maxrss is bytes on Darwin. Check peak after serialization,
        # but do not present this postcondition as an allocation-time RSS cap.
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if not 0<peak<=_DARWIN_RSS_BUDGET:
            raise MemoryError(f"Darwin peak RSS exceeds output acceptance budget: {peak}")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
