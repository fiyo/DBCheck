# RaccoonX Docker 自动升级 sidecar
# 独立小镜像：只含 python + docker CLI，不接触主程序代码/数据。
#
# 构建：docker build -t jackge12345/dbcheck-upgrader:latest deploy/sidecar
# 运行：见 deploy/docker-compose.yml 的 upgrader 服务（不要单独 docker run）。
#
# 安全：本容器持有 docker.sock（等价宿主机 root 权限），因此：
#   - 不映射任何端口到宿主机
#   - read_only 根文件系统 + tmpfs /tmp
#   - 仅操作白名单容器名（DBCHECK_TARGET_CONTAINER，默认 dbcheck）
#   - 绝不删除卷（代码中 docker rm 不带 -v）

FROM python:3.12-alpine

# docker CLI：通过挂载的 /var/run/docker.sock 与宿主机 Docker daemon 通信
RUN apk add --no-cache docker-cli ca-certificates \
    && rm -rf /var/cache/apk/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DBCHECK_UPGRADE_BRIDGE=/bridge

WORKDIR /opt/upgrader
COPY upgrader.py /opt/upgrader/upgrader.py

# 以非 root 运行：docker.sock 的访问权限由卷归属/用户组决定；
# 若宿主机 docker.sock 属 root:docker，可给本容器加 group_add（见 compose 注释）。
# 默认保留 root 以兼容大多数 Docker Desktop / 普通 Linux 安装。

ENTRYPOINT ["python", "/opt/upgrader/upgrader.py"]
