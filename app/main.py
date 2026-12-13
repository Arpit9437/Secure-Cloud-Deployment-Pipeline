import os
import socket

from fastapi import FastAPI
from fastapi.responses import JSONResponse


app = FastAPI(title="Secure Cloud Deployment API")


def pod_hostname() -> str:
    return socket.gethostname()


@app.get("/")
def root():
    return {
        "service": "secure-cloud-deployment",
        "status": "running",
        "pod": pod_hostname(),
    }


@app.get("/health")
def health():
    return {"status": "healthy", "pid": os.getpid()}


@app.get("/version")
def version():
    return {
        "app": "secure-cloud-deployment",
        "version": os.getenv("APP_VERSION", "local"),
        "hostname": pod_hostname(),
    }
