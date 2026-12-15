import json
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Tuple

from mcdreforged.api.all import PluginServerInterface

from player_last_rec.models import PlayerInfo, PlayerRecord
from player_last_rec.config import Config


def is_ignore_player(player: str, ignore_regex_list: List[str]) -> bool:
    """检查玩家是否应该被忽略"""
    return any(re.match(regex, player) is not None for regex in ignore_regex_list)


_WHITELIST_CACHE: Dict[str, Tuple[float, List[str]]] = {}


def get_whitelist_players(server: PluginServerInterface) -> List[str]:
    """获取白名单玩家列表, 文件缺失或格式错误时返回空列表

    列表命令会遍历所有玩家, 这里按文件 mtime 做缓存, 避免反复读盘。
    """
    try:
        mcdr_config = server.get_mcdr_config()
        server_path = mcdr_config.get('working_directory')
        if not server_path:
            return []
        whitelist_path = Path(server_path) / 'whitelist.json'
        try:
            mtime = whitelist_path.stat().st_mtime
        except OSError:
            return []

        cache_key = str(whitelist_path)
        cached = _WHITELIST_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime:
            return cached[1]

        with open(whitelist_path, 'r', encoding='UTF-8') as f:
            whitelist_json = json.load(f)
        players = [player['name'] for player in whitelist_json
                   if isinstance(player, dict) and 'name' in player]
        _WHITELIST_CACHE[cache_key] = (mtime, players)
        return players
    except (OSError, ValueError, TypeError):
        return []


def get_online_players(server: PluginServerInterface) -> List[str]:
    """获取在线玩家列表, online_player_api 缺失或异常时返回空列表"""
    try:
        online_player_api = server.get_plugin_instance('online_player_api')
        if online_player_api is None:
            return []
        players = online_player_api.get_player_list()
    except Exception:
        return []
    return list(players) if players else []


DATETIME_FORMATS = ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d')


def parse_datetime(value) -> Optional[datetime]:
    """解析时间字符串, 兼容旧版只存日期的数据"""
    if not value or not isinstance(value, str):
        return None
    for fmt in DATETIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def load_player_data(server: PluginServerInterface) -> Dict[str, PlayerRecord]:
    """加载玩家数据"""
    data = server.load_config_simple(
        'data.json',
        default_config={'player_list': {}},
        echo_in_console=True
    )['player_list']
    result: Dict[str, PlayerRecord] = {}
    for player, raw in data.items():
        if isinstance(raw, str):
            # Legacy format that only stored the last date
            last_date = parse_datetime(raw)
            if last_date is None:
                continue
            result[player] = PlayerRecord(last_date=last_date)
        elif isinstance(raw, dict):
            last_date = parse_datetime(raw.get('last_date') or raw.get('last_seen'))
            if last_date is None:
                continue
            result[player] = PlayerRecord(
                last_date=last_date,
                total_seconds=int(raw.get('total_seconds', 0) or 0),
                last_join=parse_datetime(raw.get('last_join')),
                last_session_seconds=int(raw.get('last_session_seconds', 0) or 0),
            )
        else:
            continue
    return result


def save_player_data(server: PluginServerInterface, data: Dict[str, PlayerRecord]) -> None:
    """保存玩家数据"""
    formatted_data = {
        player: {
            'last_date': record.last_date.strftime('%Y-%m-%d %H:%M:%S'),
            'total_seconds': record.total_seconds,
            'last_join': record.last_join.strftime('%Y-%m-%d %H:%M:%S') if record.last_join else None,
            'last_session_seconds': record.last_session_seconds,
        }
        for player, record in data.items()
    }
    server.save_config_simple({'player_list': formatted_data}, 'data.json')


def create_player_info(name: str, record: PlayerRecord, config: Config) -> PlayerInfo:
    """创建PlayerInfo实例"""
    return PlayerInfo(name=name, record=record, config=config)


def sort_players(players: List[PlayerInfo], reverse: bool = True) -> List[PlayerInfo]:
    """按最后游玩时间排序玩家列表"""
    return sorted(players, key=lambda p: p.record.last_date.timestamp(), reverse=reverse)
