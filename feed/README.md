# flac-feed deployment

`flac-feed` runs as one ECS service on Fargate Spot in `us-west-2`, publishing HYDBBA106 FLAC to
`s3://ooi-hmb-data/flac`. What it does: [README](../README.md#live-flac-feed). What readers
see: [docs/orcasound-flac-feed.md](../docs/orcasound-flac-feed.md).

| resource | name |
| --- | --- |
| image | `public.ecr.aws/p0l4c7i2/ooi-hyd-feed:latest`, plus a tag per commit |
| cluster / service | `ooi-hyd-feed` / `flac-feed-hydbba106` |
| task definition | `ooi-hyd-feed`, from [taskdef.json](taskdef.json): 0.5 vCPU, 1 GB, x86 |
| task role | `ooi-hyd-feed-task`: `s3:PutObject` on `flac/*`, `s3:ListBucket` for `flac/` |
| execution role | `PrefectEcsTaskExecutionRole` (shared with the pipeline) |
| logs | `/ecs/ooi-hyd-feed`, 90 days |
| alerts | SNS `ooi-hyd-feed-alerts`, email subscribers |
| retention | bucket lifecycle rule `flac-30-day-rolling` on `flac/` |

## Ship a code change

From the repo root, at the commit to deploy:

```bash
aws ecr-public get-login-password --region us-east-1 | docker login --username AWS --password-stdin public.ecr.aws
SHA=$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -f feed/Dockerfile \
    -t public.ecr.aws/p0l4c7i2/ooi-hyd-feed:latest -t public.ecr.aws/p0l4c7i2/ooi-hyd-feed:$SHA .
docker push public.ecr.aws/p0l4c7i2/ooi-hyd-feed:latest && docker push public.ecr.aws/p0l4c7i2/ooi-hyd-feed:$SHA
aws ecs update-service --cluster ooi-hyd-feed --service flac-feed-hydbba106 --force-new-deployment
```

amd64 because obspy has no Linux ARM wheel. The service runs one task at most
(`minimumHealthyPercent=0`), so the old task stops before the new one starts; a restart skips
windows already on S3. To roll back, push the previous commit's tag as `latest` and redeploy.

## Change what it runs

Instruments, `--dest` and `--poll-seconds` are the container command in
[taskdef.json](taskdef.json). Add instruments as repeated `--hyd-refdes`. Then:

```bash
aws ecs register-task-definition --cli-input-json file://feed/taskdef.json
aws ecs update-service --cluster ooi-hyd-feed --service flac-feed-hydbba106 --task-definition ooi-hyd-feed
```

## Check on it

```bash
aws ecs describe-services --cluster ooi-hyd-feed --services flac-feed-hydbba106 \
    --query 'services[0].[runningCount,events[0].message]'
# last hour's problems; swap the pattern for poll or wrote
aws logs filter-log-events --log-group-name /ecs/ooi-hyd-feed --filter-pattern '"ISSUE poll"' \
    --start-time $(( ($(date +%s) - 3600) * 1000 )) --query 'events[].message'
aws cloudwatch describe-alarms --alarm-name-prefix ooi-hyd-feed --query 'MetricAlarms[].[AlarmName,StateValue]'
```

| alarm | fires when |
| --- | --- |
| `ooi-hyd-feed-stalled` | no `poll` or `wrote` line for 30 min: task down or hung |
| `ooi-hyd-feed-poll-failures` | 5+ `ISSUE poll failed` in an hour |
| `ooi-hyd-feed-no-new-flac` | no FLAC written for 36 h: CI not delivering, a Navy diversion, or the feed failing |
| `ooi-hyd-feed-downloads` | over 50 GB a day downloaded from `flac/` (S3 request metrics filter `flac`) |

The first three come from metric filters on the log group (`activity`, `flac-written`,
`poll-failed`). Add an email subscriber with
`aws sns subscribe --topic-arn arn:aws:sns:us-west-2:688122822031:ooi-hyd-feed-alerts --protocol email --notification-endpoint ADDRESS`.

## Rebuild from scratch

The order the resources were created in, if the service ever has to be rebuilt:

1. ECR public repository `ooi-hyd-feed` (`us-east-1`), then build and push as above.
2. Role `ooi-hyd-feed-task`, trusted by `ecs-tasks.amazonaws.com`, with the inline policy
   `flac-upload` in the table above.
3. Log group `/ecs/ooi-hyd-feed` with 90-day retention.
4. `aws ecs register-task-definition --cli-input-json file://feed/taskdef.json`
5. Cluster `ooi-hyd-feed` with capacity providers `FARGATE` and `FARGATE_SPOT`, default
   `FARGATE_SPOT`.
6. Service `flac-feed-hydbba106`: desired count 1, `FARGATE_SPOT`, the default VPC's public
   subnets with a public IP (it pulls from public ECR and reads the raw data server), the
   default security group, `minimumHealthyPercent=0`, `maximumPercent=100`, circuit breaker
   on.
7. Lifecycle rule `flac-30-day-rolling`: prefix `flac/`, expire after 30 days, abort incomplete
   multipart uploads after 1 day. Bucket versioning is off, so expiry deletes.
8. SNS topic `ooi-hyd-feed-alerts`; the three log metric filters and alarms; the bucket request
   metrics configuration `flac` (prefix `flac/`) and the downloads alarm on `AWS/S3`
   `BytesDownloaded`.
