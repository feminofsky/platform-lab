#!/usr/bin/env bash
# GitHub-hosted Linux x86_64 runners. Never source a downloaded installer.
set -euo pipefail
tools=$(mktemp -d "$RUNNER_TEMP/intake-tools.XXXXXXXX")
cd "$tools"
curl -fsSL --retry 3 https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz -o trivy.tgz
echo "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6  trivy.tgz" | sha256sum -c -
tar -xzf trivy.tgz trivy
curl -fsSL --retry 3 https://github.com/google/go-containerregistry/releases/download/v0.22.1/go-containerregistry_Linux_x86_64.tar.gz -o crane.tgz
echo "0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0  crane.tgz" | sha256sum -c -
tar -xzf crane.tgz crane
echo "$tools" >> "$GITHUB_PATH"
