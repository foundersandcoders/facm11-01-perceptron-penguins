# Writes the eval's synthetic Hadoop-format logs, one known cause each, from a fixed seed so the files never change unless this script does.
import random
from datetime import datetime, timedelta
from pathlib import Path

LOGS = Path(__file__).parent / "logs"
START = datetime(2026, 3, 2, 9, 0, 0)
LINES = 160

# ordinary traffic every log has: (level, context, source, message)
BACKGROUND = [
    ("INFO", "main", "org.apache.hadoop.mapreduce.v2.app.MRAppMaster", "Created MRAppMaster for application appattempt_1772442000000_0007_000001"),
    ("INFO", "AsyncDispatcher event handler", "org.apache.hadoop.mapreduce.v2.app.job.impl.TaskAttemptImpl", "attempt_1772442000000_0007_m_000003_0 TaskAttempt Transitioned from NEW to UNASSIGNED"),
    ("INFO", "RMCommunicator Allocator", "org.apache.hadoop.mapreduce.v2.app.rm.RMContainerAllocator", "Recalculating schedule, headroom=<memory:4096, vCores:-3>"),
    ("INFO", "IPC Server handler 4 on 52368", "org.apache.hadoop.mapred.TaskAttemptListenerImpl", "Progress of TaskAttempt attempt_1772442000000_0007_m_000001_0 is : 0.3624012"),
    ("INFO", "ContainerLauncher #2", "org.apache.hadoop.mapreduce.v2.app.launcher.ContainerLauncherImpl", "Launching attempt_1772442000000_0007_m_000004_0"),
]
BENIGN_WARN = ("WARN", "main", "org.apache.hadoop.util.NativeCodeLoader", "Unable to load native-hadoop library for your platform... using builtin-java classes where applicable")

# the incident in each log: from line `start`, one of these every `every` lines
INCIDENTS = {
    "rm_unreachable": {"start": 70, "every": 2, "lines": [
        ("ERROR", "RMCommunicator Allocator", "org.apache.hadoop.mapreduce.v2.app.rm.RMContainerAllocator", "ERROR IN CONTACTING RM."),
        ("WARN", "RMCommunicator Allocator", "org.apache.hadoop.ipc.Client", "Failed to connect to server: rm-01.cluster.local/10.20.0.5:8030: retries get failed due to exceeded maximum allowed retries number: 0"),
    ]},
    "disk_full": {"start": 60, "every": 3, "lines": [
        ("ERROR", "DataXceiver for client DFSClient_NONMAPREDUCE_12 at /10.20.0.14:50010", "org.apache.hadoop.hdfs.server.datanode.DataNode", "dn-03.cluster.local:50010:DataXceiver error processing WRITE_BLOCK operation: java.io.IOException: No space left on device"),
        ("WARN", "DataNode: [[[DISK]file:/data/1/dfs/dn/]]", "org.apache.hadoop.util.DiskChecker", "Volume /data/1/dfs/dn has 0 bytes free, below the reserved threshold"),
    ]},
    "jvm_pause": {"start": 80, "every": 4, "lines": [
        ("WARN", "org.apache.hadoop.util.JvmPauseMonitor$Monitor@3f2a", "org.apache.hadoop.util.JvmPauseMonitor", "Detected pause in JVM or host machine (eg GC): pause of approximately 14873ms"),
        ("ERROR", "LeaseRenewer:hadoop@nn-01.cluster.local:8020", "org.apache.hadoop.hdfs.LeaseRenewer", "Failed to renew lease for [DFSClient_NONMAPREDUCE_12] for 31 seconds. Will retry shortly ..."),
    ]},
    "healthy": {"start": LINES, "every": 1, "lines": []},
    # held-out: written before any version of the workflow was run on them
    "namenode_safemode": {"start": 50, "every": 3, "lines": [
        ("ERROR", "main", "org.apache.hadoop.mapreduce.v2.app.MRAppMaster", "org.apache.hadoop.hdfs.server.namenode.SafeModeException: Cannot create file /user/etl/.staging/job_0007/job.xml. Name node is in safe mode."),
        ("WARN", "main", "org.apache.hadoop.hdfs.DFSClient", "Waiting for the NameNode to leave safe mode"),
    ]},
    "kerberos_expired": {"start": 90, "every": 3, "lines": [
        ("ERROR", "IPC Client (1874223) connection to nn-01.cluster.local/10.20.0.2:8020", "org.apache.hadoop.security.UserGroupInformation", "PriviledgedActionException as:etl (auth:KERBEROS) cause:javax.security.sasl.SaslException: GSS initiate failed [Caused by GSSException: No valid credentials provided (Mechanism level: Failed to find any Kerberos tgt)]"),
        ("WARN", "IPC Client (1874223) connection to nn-01.cluster.local/10.20.0.2:8020", "org.apache.hadoop.ipc.Client", "Exception encountered while connecting to the server : javax.security.sasl.SaslException: GSS initiate failed"),
    ]},
}


def log_name(seed: int) -> str:
    """Neutral file names, so the name doesn't give the cause away to Claude (cases.json maps them back)."""
    return f"cluster_{seed + 1:02d}.log"


def make_log(name: str, seed: int) -> str:
    rng = random.Random(seed)
    incident = INCIDENTS[name]
    now, out = START, []
    for i in range(LINES):
        now += timedelta(milliseconds=rng.randint(80, 2500))
        if i >= incident["start"] and incident["lines"] and (i - incident["start"]) % incident["every"] == 0:
            line = incident["lines"][(i // incident["every"]) % len(incident["lines"])]
        elif i in (5, 41):
            line = BENIGN_WARN
        else:
            line = rng.choice(BACKGROUND)
        level, context, source, message = line
        out.append(f"{now:%Y-%m-%d %H:%M:%S},{now.microsecond // 1000:03d} {level} [{context}] {source}: {message}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    LOGS.mkdir(exist_ok=True)
    for seed, name in enumerate(INCIDENTS):
        path = LOGS / log_name(seed)
        path.write_text(make_log(name, seed))
        print(f"wrote {path} ({name})")
