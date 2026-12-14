"""本地 SQL Server 的独占临时资源，口令只经 stdin 写入容器 tmpfs。"""

from contextlib import contextmanager, ExitStack

from .packages import require


@contextmanager
def instance(capture, image, name, label, owner, password):
    marker = f"{label}={owner}"
    volume, network = name + "-data", name + "-net"

    def remove(kind, identifier):
        prefix = ["docker", kind]
        _, actual = capture("owner-" + kind, [*prefix, "ls", "-q", "--filter", "label=" + marker,
                                              *(["--no-trunc"] if kind != "volume" else []),
                                              *(["-a"] if kind == "container" else [])])
        require(actual.split() == [identifier], f"{kind} 归属不符")
        capture("remove-" + kind, [*prefix, "rm", *(["-f"] if kind == "container" else []), identifier])
        _, rest = capture("residual-" + kind, [*prefix, "ls", "-q", "--filter", "label=" + marker,
                                               *(["-a"] if kind == "container" else [])])
        require(not rest.strip(), f"{kind} 回收不完整")

    with ExitStack() as stack:
        _, nid = capture("network-create", ["docker", "network", "create", "--label", marker, network])
        stack.callback(remove, "network", nid.strip())
        capture("volume-create", ["docker", "volume", "create", "--label", marker, volume])
        stack.callback(remove, "volume", volume)
        _, cid = capture("sql-create", ["docker", "create", "--platform", "linux/amd64", "--pull=never",
            "--network", network, "--name", name, "--label", marker, "--cpus", "2", "--user", "0:0",
            "--mount", f"type=volume,source={volume},target=/var/opt/mssql",
            "--tmpfs", "/run/secrets:rw,noexec,nosuid,size=1m", "-p", "127.0.0.1::1433",
            "-e", "ACCEPT_EULA=Y", "-e", "MSSQL_PID=Developer", "--entrypoint", "/bin/bash", image, "-c",
            'until test -s /run/secrets/sts-sa; do sleep 0.2; done; '
            'export MSSQL_SA_PASSWORD="$(cat /run/secrets/sts-sa)"; '
            'exec runuser --preserve-environment -u mssql -- /opt/mssql/bin/launch_sqlservr.sh /opt/mssql/bin/sqlservr'])
        cid = cid.strip()
        stack.callback(remove, "container", cid)
        capture("sql-start", ["docker", "start", cid])
        capture("sql-init", ["docker", "exec", "-i", cid, "sh", "-c",
                "umask 077; cat >/run/secrets/key && mv /run/secrets/key /run/secrets/sts-sa"],
                data=password, input_label="<private>")
        yield cid
