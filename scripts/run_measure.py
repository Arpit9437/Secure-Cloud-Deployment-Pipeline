#!/usr/bin/env python3
import json
import subprocess
import sys
import time


def main() -> int:
    if len(sys.argv) != 5:
        print("usage: run_measure.py INSTANCE_ID AWS_REGION observe|recovery REQUESTS", file=sys.stderr)
        return 2

    instance_id, region, mode, requests = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    if mode not in {"observe", "recovery"}:
        print("mode must be observe or recovery", file=sys.stderr)
        return 2

    script = open("scripts/measure.sh", "r", encoding="utf-8").read()
    command = json.dumps({
        "commands": [
            "cat > /tmp/measure.sh <<'MEASURE_EOF'",
            script,
            "MEASURE_EOF",
            f"sudo bash /tmp/measure.sh {mode} {requests}",
        ]
    })

    result = subprocess.run(
        [
            "aws", "ssm", "send-command",
            "--instance-ids", instance_id,
            "--document-name", "AWS-RunShellScript",
            "--parameters", command,
            "--region", region,
            "--output", "json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    command_id = json.loads(result.stdout)["Command"]["CommandId"]

    deadline = time.time() + 300
    while time.time() < deadline:
        status_result = subprocess.run(
            [
                "aws", "ssm", "get-command-invocation",
                "--command-id", command_id,
                "--instance-id", instance_id,
                "--region", region,
                "--output", "json",
            ],
            capture_output=True,
            text=True,
        )
        if status_result.returncode == 0:
            invocation = json.loads(status_result.stdout)
            status = invocation["Status"]
            if status not in {"Pending", "InProgress", "Delayed"}:
                sys.stdout.write(invocation.get("StandardOutputContent", ""))
                sys.stderr.write(invocation.get("StandardErrorContent", ""))
                return 0 if status == "Success" else 1
        time.sleep(2)

    print("SSM command timed out", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
