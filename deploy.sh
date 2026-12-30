#! /bin/bash
set -euo pipefail

registry=829357598265.dkr.ecr.eu-west-1.amazonaws.com
date=$(date +%s)
image=${registry}/k-order:${date}
bot_image=${registry}/k-order:bot-${date}

aws ecr get-login-password --region eu-west-1 | docker login --username AWS --password-stdin ${registry}

# Lambda refuses the attestations that recent Docker versions add by default.
docker build --platform linux/amd64 --provenance=false -t ${image} .
docker build --platform linux/amd64 --provenance=false -f Dockerfile.bot -t ${bot_image} .
docker push ${image}
docker push ${bot_image}
echo New images are: ${image} and ${bot_image}

cd pulumi
export GODEBUG=asyncpreemptoff=1
pulumi config set image-tag ${date}
pulumi up
