"""日志工具。"""
import logging
import os
import sys

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def setup_logger(name: str = "service-manager") -> logging.Logger:
    """初始化全局 logger，同时输出到控制台和文件。"""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 文件 handler
    log_dir = os.path.join(_APP_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    fh = logging.FileHandler(os.path.join(log_dir, "app.log"), encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # 控制台 handler（打包后无控制台则跳过）
    try:
        ch = logging.StreamHandler(sys.stderr)
        ch.setFormatter(fmt)
        logger.addHandler(ch)
    except Exception:
        pass

    return logger


def get_logger(name: str) -> logging.Logger:
    """按模块获取子 logger。"""
    return logging.getLogger("service-manager." + name)