import shutil
from pathlib import Path

from mcdreforged.api.all import *

from player_last_rec.commands import CommandManager
from player_last_rec.config import Config


command_manager: CommandManager = None

# 旧版插件 id, 仅用于首次启动时迁移旧配置目录, 不要修改
_LEGACY_PLUGIN_ID = 'player_last_play'


def _migrate_legacy_data(server: PluginServerInterface) -> None:
    """兼容旧版 PlayerLastPlay: 首次加载时复制旧目录下的 config.json / data.json"""
    try:
        new_folder = Path(server.get_data_folder())
        legacy_folder = new_folder.parent / _LEGACY_PLUGIN_ID
        if not legacy_folder.is_dir():
            return
        new_folder.mkdir(parents=True, exist_ok=True)
        for file_name in ('config.json', 'data.json'):
            src = legacy_folder / file_name
            dst = new_folder / file_name
            if src.is_file() and not dst.exists():
                shutil.copy2(src, dst)
                server.logger.info(f'已从旧版 PlayerLastPlay 迁移 {file_name}')
    except Exception:
        server.logger.warning('迁移旧版 PlayerLastPlay 配置失败, 将使用默认配置')


def on_load(server: PluginServerInterface, old):
    global command_manager
    _migrate_legacy_data(server)
    config = server.load_config_simple(target_class=Config)
    config.validate()  # 验证配置有效性

    if not config.whitelist_only_migrated:
        # 默认只显示白名单玩家, 对旧配置做一次性迁移
        config.only_whitelist_player = True
        config.whitelist_only_migrated = True
        server.save_config_simple(config)
        server.logger.info('列表已默认只显示白名单玩家 (only_whitelist_player=true), 如需关闭请修改 config.json')

    command_manager = CommandManager(server, config)
    server.register_help_message('!!plr', '获取玩家最后一次游玩时间')


def on_player_left(server: PluginServerInterface, player: str):
    if command_manager is not None:
        command_manager.update_player_time(player)


def on_player_joined(server: PluginServerInterface, player: str, info):
    if command_manager is not None:
        command_manager.mark_player_joined(player)
