"""Versioned overrides. Defaults come from the existing launcher registry."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading

from learning import PROFILES
import compatibility as compat

CONFIG = Path(__file__).with_name('study-config.json')
LOCK = threading.RLock()
KEY = re.compile(r'(?:(?:CTRL|SHIFT|ALT)\+)*(?:[A-Z0-9]|F(?:[1-9]|1[0-9]|2[0-4]))')
FIELDS = {'mode','jp_key','zh_key','source','clipboard_lang','debounce_ms','processes'}


def defaults(game):
    gid = game['id']
    names = PROFILES.get(gid, ('','',''))[1]
    exes = [x for x in names.split('|') if x]
    target = Path(game.get('launch_target') or '')
    if target.suffix.lower()=='.exe' and target.name not in exes:
        exes.append(target.name)
    return dict(mode='native' if compat.profile(game).get('jp_key') or game.get('native_bilingual') is True or gid in PROFILES and game.get('launch_type')=='steam' else 'pairs',
                jp_key=compat.profile(game).get('jp_key'), zh_key=compat.profile(game).get('zh_key'),
                source='ocr', clipboard_lang='ja', debounce_ms=250, processes=exes)


def validate(raw):
    if not isinstance(raw,dict) or set(raw)!=FIELDS:
        raise ValueError('配置字段不完整或未知')
    cfg = dict(raw)
    for name, options in [('mode',('off','native','pairs')), ('source',('ocr','clipboard')),
                          ('clipboard_lang',('ja','zh'))]:
        if cfg[name] not in options:
            raise ValueError('无效选项 '+name)
    for name in ('jp_key','zh_key'):
        value = cfg[name]
        if value is None:
            continue
        if not isinstance(value,str) or len(value)>24 or not KEY.fullmatch(value.upper()):
            raise ValueError('无效语言键 '+name)
        parts=value.upper().split('+')
        if len(parts)!=len(set(parts)):
            raise ValueError('重复修饰键')
        cfg[name]='+'.join(sorted(parts[:-1])+parts[-1:])
    if cfg['jp_key'] and cfg['jp_key']==cfg['zh_key']:
        raise ValueError('中日文快捷键不能相同')
    ms = cfg['debounce_ms']
    if type(ms)!=int or not 100<=ms<=3000:
        raise ValueError('debounce_ms 应为 100 至 3000 的整数')
    names = cfg['processes']
    if (not isinstance(names,list) or len(names)>16 or
        any(not isinstance(n,str) or not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]{1,220}\.exe',n,re.I)
            or n!=n.strip() for n in names)):
        raise ValueError('processes 只能填写 exe 文件名')
    if not names and cfg['source']=='clipboard' and cfg['mode']!='off':
        raise ValueError('剪贴板通道需指定游戏进程')
    return cfg


def load():
    if not CONFIG.exists():
        return {}
    data=json.loads(CONFIG.read_text('utf-8-sig'))
    if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('games'),dict):
        raise ValueError('学习配置格式损坏')
    return {gid:validate(cfg) for gid,cfg in data['games'].items()}


def eligible(game):
    return not compat.is_psp(game)


def find(games,gid):
    game=next((g for g in games if g['id']==gid and eligible(g)),None)
    if game is None:
        raise ValueError('未找到可配置的游戏')
    return game


def get(games,gid=None):
    saved=load()
    if gid is not None:
        game=find(games,gid)
        return saved.get(gid, defaults(game))
    return {g['id']:saved.get(g['id'],defaults(g)) for g in games
            if eligible(g) and (g['id'] in saved or g['id'] in PROFILES)}


def update(games,gid,patch):
    game=find(games,gid)
    if not isinstance(patch,dict) or not patch or set(patch)-FIELDS:
        raise ValueError('请提供有效的配置字段')
    with LOCK:
        data=load()
        cfg=validate({**data.get(gid,defaults(game)),**patch})
        data[gid]=cfg
        payload=json.dumps(dict(version=1,games=data),ensure_ascii=False,indent=2)
        fd,tmp=tempfile.mkstemp(dir=CONFIG.parent,prefix='.study-',suffix='.tmp')
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,CONFIG)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return cfg


def profiles(games,configs):
    result=dict(PROFILES)
    for g in games:
        gid=g['id']
        if gid not in configs:
            continue
        c=configs[gid]
        if c['mode']=='off':
            result.pop(gid,None)
            continue
        title=g.get('title') or gid
        hint=PROFILES.get(gid,(None,None,'读当前对白，匹配已确认的本地对照。'))[2]
        if c['mode']=='native' and (c['jp_key'] or c['zh_key']):
            hint='游戏内切换 · 日文 {} / 中文 {}'.format(c['jp_key'] or '未设置',c['zh_key'] or '未设置')
        elif c['mode']=='pairs' and gid in PROFILES and defaults(g)['mode']=='native':
            hint='助手内切换已确认的对照 · Alt + F6'
        if c['source']=='clipboard':
            hint+=' · 剪贴板输入（'+('日' if c['clipboard_lang']=='ja' else '中')+'文）'
        result[gid]=(title,'|'.join(c['processes']),hint)
    return result
