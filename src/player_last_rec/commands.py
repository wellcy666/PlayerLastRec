import math
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

from mcdreforged.api.all import *

from player_last_rec.config import Config
from player_last_rec.models import PlayerInfo, PlayerRecord
from player_last_rec.utils import (
    get_online_players, is_ignore_player, get_whitelist_players,
    load_player_data, save_player_data, create_player_info, sort_players
)


class CommandManager:

    def __init__(self, server: PluginServerInterface, config: Config):
        self.server = server
        self.config = config
        self.data = load_player_data(server)
        self._session_start_times: Dict[str, datetime] = {}
        self._online_players: Set[str] = set()
        self._warm_up_online_sessions()
        self._register_commands()

    def _register_commands(self) -> None:
        """注册所有命令"""
        builder = SimpleCommandBuilder()
        builder.command('!!plr list', self.list_players)
        builder.command('!!plr list <index>', self.list_players)
        builder.command('!!plr get <player>', self.get_player)
        builder.command('!!plr clean <player>', self.clean_player)
        builder.command('!!plr reset <player>', self.reset_player_total)
        builder.command('!!plr help', self.show_help)
        builder.command('!!plr', self.show_help)
        builder.arg('player', Text)
        builder.arg('index', Integer)
        builder.register(self.server)

    def show_help(self, source: CommandSource) -> None:
        """显示帮助信息"""
        help_msg = RTextList()
        (help_msg.append('--------', RText(' Player Last Rec ', color=RColor.green), '--------', '\n')
                .append(RText('!!plr help', color=RColor.green).c(RAction.run_command, '!!plr help'), ' - ',
                        RText('显示帮助信息', color=RColor.red), '\n')
                .append(RText('!!plr list [index]', color=RColor.green).c(RAction.suggest_command, '!!plr list '), ' - ',
                        RText('显示玩家列表, index代表页数', color=RColor.red), '\n')
                .append(RText('!!plr get <player>', color=RColor.green).c(RAction.suggest_command, '!!plr get '), '-',
                        RText('获取玩家的最后游玩时间与总在线时长', color=RColor.red), '\n')
                .append(RText('!!plr clean <player>', color=RColor.green).c(RAction.suggest_command, '!!plr clean '), '-',
                        RText('清除玩家的游玩时间信息', color=RColor.red), '\n')
                .append(RText('!!plr reset <player>', color=RColor.green).c(RAction.suggest_command, '!!plr reset '), '-',
                        RText('重置玩家的累计在线时长', color=RColor.red), '\n')
                .append('-----------------------------------')
        )
        source.reply(help_msg)

    def list_players(self, source: CommandSource, context: dict) -> None:
        """列出玩家列表"""
        index = context.get('index', 1) - 1
        if index < 0:
            return source.reply("查询页数不能小于1")

        online_players = self._collect_online_players()
        result_list = self._prepare_player_list(online_players)

        if not result_list:
            return source.reply(RTextList('------ 玩家列表 ------\n',
                                          RText('<<< 第0页/共0页 >>>')))

        pages = math.ceil(len(result_list) / self.config.pageSize)
        if not (0 <= index < pages):
            return source.reply('超过总页数,无法查询')

        start = index * self.config.pageSize
        end = start + self.config.pageSize
        current_page = result_list[start:end]

        resp = RTextList('------ 玩家列表 ------\n')
        name_width = max(len(player) for player, _, _, _ in current_page)
        for player, info, is_online, color in current_page:
            resp.append(self._format_player_entry(player, info, is_online, color, name_width))

        resp.append(self._create_pagination_controls(index, pages))
        source.reply(resp)

    def get_player(self, source: CommandSource, context: dict) -> None:
        """获取玩家信息"""
        player = context['player']
        online_players = self._collect_online_players()

        if player in online_players:
            total_seconds = self._get_total_seconds(player)
            total_str = self._format_total_seconds(total_seconds)
            resp = RText(f'玩家{player}当前在线, 总在线时长 {total_str}').set_color(RColor.green)
        elif player in self.data:
            record = self.data[player]
            player_info = create_player_info(player, record, self.config)
            time_fmt = '%Y-%m-%d %H:%M' if record.has_session_detail else '%Y-%m-%d'
            resp = (RText(f'玩家{player}最近的游玩时间为{record.last_date.strftime(time_fmt)}, 总在线时长 {player_info.formatted_total_time}')
                    .set_color(player_info.activity.color))
        else:
            resp = RText(f'当前没有玩家{player}的游玩时间').set_color(RColor.yellow)

        source.reply(resp)

    def clean_player(self, source: CommandSource, context: dict) -> None:
        """清除玩家信息"""
        if self.server.get_permission_level(source) < 3:
            return source.reply(RText('你没有权限清除玩家的最近游玩时间').set_color(RColor.red))

        player = context['player']
        if player in self.data:
            del self.data[player]
            save_player_data(self.server, self.data)
            self._session_start_times.pop(player, None)
            resp = RText(f'已清除玩家{player}最近的游玩时间').set_color(RColor.green)
        else:
            resp = RText(f'当前没有玩家{player}的游玩时间').set_color(RColor.red)

        source.reply(resp)

    def reset_player_total(self, source: CommandSource, context: dict) -> None:
        """重置玩家的累计在线时长"""
        if self.server.get_permission_level(source) < 3:
            return source.reply(RText('你没有权限重置玩家的累计在线时长').set_color(RColor.red))

        player = context['player']
        record = self.data.get(player)
        if record is None:
            return source.reply(RText(f'当前没有玩家{player}的游玩记录').set_color(RColor.red))

        record.total_seconds = 0
        if player in self._session_start_times:
            self._session_start_times[player] = datetime.now()

        save_player_data(self.server, self.data)
        source.reply(RText(f'已重置玩家{player}的累计在线时长').set_color(RColor.green))

    def mark_player_joined(self, player: str) -> None:
        """记录玩家加入时间"""
        if not self._is_trackable(player):
            self._session_start_times.pop(player, None)
            self._online_players.discard(player)
            return

        self._online_players.add(player)
        self._session_start_times[player] = datetime.now()

    def update_player_time(self, player: str) -> None:
        """更新玩家最后游玩时间并累计在线时长"""
        if not self._is_trackable(player):
            self._session_start_times.pop(player, None)
            self._online_players.discard(player)
            return

        self._online_players.discard(player)
        now = datetime.now()
        session_start = self._session_start_times.pop(player, None)
        record = self.data.get(player)

        if record is None:
            record = PlayerRecord(last_date=now)
            self.data[player] = record

        record.last_date = now

        if session_start is not None:
            session_seconds = int((now - session_start).total_seconds())
            record.add_session(session_seconds)
            record.last_join = session_start
            record.last_session_seconds = session_seconds
        else:
            self.server.logger.debug(f'player {player} left without recorded join time, skipping session accumulation')

        save_player_data(self.server, self.data)
        self.server.logger.debug(f'player {player} last play time updated!!')

    def _prepare_player_list(self, online_players: List[str]) -> List[Tuple[str, Optional[PlayerInfo], bool, RColor]]:
        """准备玩家列表数据"""
        result_list: List[Tuple[str, Optional[PlayerInfo], bool, RColor]] = []

        # 添加在线玩家
        for player in online_players:
            if not self._is_trackable(player):
                continue
            info = create_player_info(player, self.data[player], self.config) if player in self.data else None
            result_list.append((player, info, True, RColor.green))

        # 添加离线玩家
        offline_players: List[PlayerInfo] = []
        for player, record in self.data.items():
            if player not in online_players and self._is_trackable(player):
                player_info = create_player_info(player, record, self.config)
                offline_players.append(player_info)

        sorted_players = sort_players(offline_players, self.config.reverse)
        for player in sorted_players:
            # 离线玩家统一使用灰色, 不再按活跃度上色
            result_list.append((player.name, player, False, RColor.gray))

        return result_list

    def _format_player_entry(self, player: str, info: Optional[PlayerInfo], is_online: bool, color: RColor, name_width: int = 0) -> RTextList:
        """格式化玩家条目: 在线绿色置顶, 离线灰色, 名字列按当前页最宽玩家名对齐"""
        padding = ' ' * max(0, name_width - len(player))

        name_text = RText(player, color=RColor.green if is_online else RColor.gray)
        name_text.h(self._build_player_hover(player, info, is_online))

        if is_online:
            total_seconds = self._get_total_seconds(player)
            session_start = self._session_start_times.get(player)
            session_seconds = int((datetime.now() - session_start).total_seconds()) if session_start is not None else 0
            session_desc = self._format_duration(session_seconds) if session_start is not None else '-'
            return RTextList(
                RText('|-> ', color=RColor.gray),
                name_text,
                padding,
                RText(' | 在线 ', color=RColor.gray),
                RText(session_desc, color=RColor.white),
                RText(' | 累计 ', color=RColor.gray),
                RText(self._format_total_seconds(total_seconds), color=RColor.white),
                '\n'
            )

        if info is None:
            return RTextList(
                RText('|-> ', color=RColor.gray),
                name_text,
                padding,
                RText(' | 暂无游玩记录', color=RColor.gray),
                '\n'
            )

        days = info.days_offline
        days_desc = self._format_days_desc(days)
        return RTextList(
            RText('|-> ', color=RColor.gray),
            name_text,
            padding,
            RText(' | 最后 ', color=RColor.gray),
            RText(days_desc, color=RColor.white),
            RText(' | 累计 ', color=RColor.gray),
            RText(info.formatted_total_time, color=RColor.white),
            '\n'
        )

    def _build_player_hover(self, player: str, info: Optional[PlayerInfo], is_online: bool) -> RTextList:
        """构建玩家名字的悬停详情"""
        hover = RTextList(
            RText(player, color=RColor.green if is_online else RColor.gray),
            RText(' · ', color=RColor.dark_gray),
            RText('在线' if is_online else '离线', color=RColor.green if is_online else RColor.gray),
            '\n'
        )

        if is_online:
            session_start = self._session_start_times.get(player)
            total_seconds = self._get_total_seconds(player)
            if session_start is not None:
                session_seconds = int((datetime.now() - session_start).total_seconds())
                hover.append(RText('本次上线: ', color=RColor.gray),
                             RText(session_start.strftime('%Y-%m-%d %H:%M'), color=RColor.white), '\n')
                hover.append(RText('本次在线: ', color=RColor.gray),
                             RText(self._format_duration(session_seconds), color=RColor.white), '\n')
            hover.append(RText('累计在线: ', color=RColor.gray),
                         RText(self._format_total_seconds(total_seconds), color=RColor.white))
            record = self.data.get(player)
            if record is not None and record.has_session_detail:
                hover.append('\n', RText('上次下线: ', color=RColor.gray),
                             RText(record.last_date.strftime('%Y-%m-%d %H:%M'), color=RColor.white))
            return hover

        if info is None:
            hover.append(RText('暂无游玩记录', color=RColor.gray))
            return hover

        days = info.days_offline
        days_desc = self._format_days_desc(days)
        if info.record.has_session_detail:
            hover.append(RText('本次上线: ', color=RColor.gray),
                         RText(info.record.last_join.strftime('%Y-%m-%d %H:%M'), color=RColor.white), '\n')
            hover.append(RText('最后下线: ', color=RColor.gray),
                         RText(f'{info.record.last_date.strftime("%Y-%m-%d %H:%M")}（{days_desc}）', color=RColor.white), '\n')
            if info.record.last_session_seconds > 0:
                hover.append(RText('本次在线: ', color=RColor.gray),
                             RText(self._format_duration(info.record.last_session_seconds), color=RColor.white), '\n')
        else:
            # 旧版数据只记录了日期, 没有具体时分
            hover.append(RText('最后下线: ', color=RColor.gray),
                         RText(f'{info.record.last_date.strftime("%Y-%m-%d")}（{days_desc}, 旧记录无具体时间）', color=RColor.white), '\n')
        hover.append(RText('累计在线: ', color=RColor.gray),
                     RText(info.formatted_total_time, color=RColor.white))
        return hover

    def _create_pagination_controls(self, current_page: int, total_pages: int) -> RTextList:
        """创建分页控制"""
        return RTextList(
            RText('<<<', color=RColor.white)
            .h('上一页')
            .c(RAction.run_command, f'!!plr list {current_page}'),
            RText(f'第{current_page + 1}页/共{total_pages}页'),
            RText('>>>', color=RColor.white)
            .h('下一页')
            .c(RAction.run_command, f'!!plr list {current_page + 2}')
        ).set_color(RColor.gray)

    def _warm_up_online_sessions(self) -> None:
        """初始化当前在线玩家的会话开始时间"""
        now = datetime.now()
        for player in get_online_players(self.server):
            if self._is_trackable(player):
                self._session_start_times[player] = now
                self._online_players.add(player)

    def _collect_online_players(self) -> List[str]:
        """在线玩家列表: 优先使用 online_player_api, 缺失时回退到进出服事件维护的集合"""
        players: List[str] = []
        for player in get_online_players(self.server):
            if self._is_trackable(player) and player not in players:
                players.append(player)
        for player in self._online_players:
            if self._is_trackable(player) and player not in players:
                players.append(player)
        return players

    def _is_trackable(self, player: str) -> bool:
        if is_ignore_player(player, self.config.ignorePlayerRegexes):
            return False
        if self.config.only_whitelist_player:
            whitelist_players = get_whitelist_players(self.server)
            return player in whitelist_players
        return True

    def _get_total_seconds(self, player: str) -> int:
        record = self.data.get(player)
        total = record.total_seconds if record else 0
        session_start = self._session_start_times.get(player)
        if session_start:
            total += int((datetime.now() - session_start).total_seconds())
        return total

    def _format_total_seconds(self, seconds: int) -> str:
        dummy_record = PlayerRecord(last_date=datetime.now(), total_seconds=seconds)
        dummy_info = PlayerInfo(name='', record=dummy_record, config=self.config)
        return dummy_info.formatted_total_time

    @staticmethod
    def _format_duration(seconds: int) -> str:
        """把秒数格式化为本次在线时长的紧凑文本, 例如 35s / 12m / 3h 20m / 1d 4h"""
        seconds = max(0, int(seconds))
        if seconds < 60:
            return f'{seconds}s'
        days, remainder = divmod(seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes = remainder // 60
        if days:
            return f'{days}d {hours}h'
        if hours:
            return f'{hours}h {minutes}m'
        return f'{minutes}m'

    @staticmethod
    def _format_days_desc(days: int) -> str:
        """把离线天数格式化为口语化描述"""
        if days <= 0:
            return '今天'
        if days == 1:
            return '昨天'
        return f'{days} 天前'
