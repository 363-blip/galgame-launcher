"""Import only supplied text. Filenames are metadata, never paths to open."""
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import io
import json
from pathlib import PurePath
import re
import unicodedata

import pairs

LIMIT = 250000
VOICE = re.compile(r'(?i)(?:vo[_-][\w.-]+|[^\s|,\[\]"]+\.(?:ogg|wav))')
TAG = re.compile(r'''(?ix)^\[?(voice(?:_id)?|scene|line)\s*[:=]\s*(?:"([^"]+)"|'([^']+)'|([^\s|,\]]+))\]?''')
BRACKET = re.compile(r'^\[([^\]]+)\]')
COLUMNS = re.compile(r'^([^\s|=:\[\]]+)[\t|](\d{1,10})[\t|](.*)$')
NUMBER = re.compile(r'^(\d{1,10})[\t|](.*)$')


def norm(value):
    return unicodedata.normalize('NFKC',value).strip().casefold()


def column(value):
    if value is None:
        return ''
    if not isinstance(value,str) or '\x00' in value or '\ufffd' in value:
        raise ValueError('对白需为无损解码的文本')
    return value.strip()


@dataclass(frozen=True)
class Line:
    row: int
    text: str
    voice: str = ''
    scene: str = ''
    line: int | None = None
    ordinal: int = 0
    error: str = ''


def file_scene(filename,lang):
    """Infer only an explicit language suffix, never just 'ja.txt'/'zh.txt'."""
    stem=norm(PurePath(filename).stem)
    suffix=r'(?:ja|jp|ja[-_]jp|jpn)' if lang=='ja' else r'(?:zh|zh[-_](?:cn|hans)|chs|cn)'
    match=re.fullmatch(r'(.+?)[_.-]'+suffix,stem)
    return match[1] if match else ''


def script(content, initial=''):
    scene=norm(initial)
    sequence=Counter()
    for row,raw in enumerate(content.splitlines(),1):
        line=raw.strip()
        if not line or line.startswith(('#','//',';')):
            continue
        if len(line)>4096 or row>LIMIT*2:
            raise ValueError(f'脚本第 {row} 行超限')
        meta={}
        error=''
        m=COLUMNS.match(line)
        if m and not VOICE.fullmatch(m[1]):
            meta.update(scene=m[1],line=m[2])
            line=m[3]
        while line:
            if tag:=TAG.match(line):
                k=tag[1].lower().replace('_id','')
                value=tag[2] or tag[3] or tag[4]
                line=line[tag.end():]
            elif bracket:=BRACKET.match(line):
                value=bracket[1].strip()
                k='voice' if VOICE.fullmatch(value) else 'line' if value.isdecimal() else 'scene'
                if k=='scene' and line[bracket.end():].strip() and not line[bracket.end():].startswith('['):
                    break  # a possible speaker name, never infer a scene from it
                line=line[bracket.end():]
            elif m:=NUMBER.match(line):
                k,value,line='line',m[1],m[2]
            else:
                token=re.split(r'[\s|,]',line,1)[0]
                if not VOICE.fullmatch(token):
                    break
                k,value='voice',token
                line=line[len(token):]
            line=line.lstrip(' \t|,')
            if k in meta:
                error='duplicate_tag'
            meta[k]=value
        if 'scene' in meta:
            scene=norm(meta['scene'])
        if not line and set(meta)=={'scene'} and not error:
            continue
        num=None
        if 'line' in meta:
            if re.fullmatch(r'[0-9]{1,10}',meta['line']):
                num=int(meta['line'])
            else:
                error='bad_line'
        name=norm(meta.get('voice','')).replace('\\','/').rsplit('/',1)[-1]
        v=re.sub(r'\.(ogg|wav)$','',name)
        if ('voice' in meta and v in ('','-','null','none')) or re.match(r'(?i)^(voice(_id)?|line|scene)\s*[:=]',line):
            error='bad_anchor'
        sequence[scene]+=1
        yield Line(row,line,v,scene,num,sequence[scene],error)


def table(content,ext):
    if ext=='.json':
        rows=json.loads(content)
        if isinstance(rows,dict):
            rows=rows.get('pairs')
        if not isinstance(rows,list):
            raise ValueError('JSON 需要数组或 pairs 数组')
    else:
        rows=csv.reader(io.StringIO(content,newline=''),delimiter='\t' if ext=='.tsv' else ',',strict=True)
    order=header=None
    for i,row in enumerate(rows,1):
        if i>LIMIT:
            raise ValueError('对照表行数超限')
        anchor=''
        if isinstance(row,dict):
            if 'ja' in row and 'jp' in row:
                raise ValueError('重复日文列')
            if not any(k in row for k in ('ja','jp','zh')):
                raise ValueError(f'第 {i} 条缺少 ja/zh 字段')
            a,b=row.get('ja',row.get('jp')),row.get('zh')
            metadata=row
        elif isinstance(row,list):
            if not row:
                continue
            if order is None and ext!='.json':
                header=[norm(v) for v in row]
                if 'zh' in header and ('ja' in header or 'jp' in header):
                    if header.count('zh')!=1 or header.count('ja')+header.count('jp')!=1:
                        raise ValueError('重复语言列')
                    order=(header.index('ja' if 'ja' in header else 'jp'),header.index('zh'),len(header))
                    continue
            if order is None:
                order=(0,1,2)
                header=None
            if len(row)!=order[2]:
                raise ValueError(f'第 {i} 条列数错误，取消整批导入')
            a,b=row[order[0]],row[order[1]]
            metadata=dict(zip(header,row)) if header else {}
        else:
            raise ValueError(f'第 {i} 条不是双语记录')
        for key in ('voice_id','voice','id'):
            v=metadata.get(key)
            if v is not None and v!='':
                if type(v) not in (str,int):
                    raise ValueError('ID 类型错误')
                anchor=norm(str(v))
                if key!='id':
                    anchor=re.sub(r'\.(ogg|wav)$','',anchor.replace('\\','/').rsplit('/',1)[-1])
                break
        if not anchor and metadata.get('scene') and metadata.get('line') not in ('',None):
            anchor=(norm(str(metadata['scene'])),str(metadata['line']).lstrip('0') or '0')
        yield Line(i,column(a)),Line(i,column(b)),anchor


class Report:
    def __init__(self):
        self.accepted=[]
        self.methods=Counter()
        self.reasons=Counter()
        self.samples=[]
        self.conflicts=0
        self.ja=self.zh=0

    def skip(self,reason,ja=None,zh=None,conflict=False):
        self.reasons[reason]+=1
        self.conflicts+=int(conflict)
        if len(self.samples)<30:
            self.samples.append(dict(reason=reason,ja_row=ja.row if ja else None,
                                     zh_row=zh.row if zh else None))

    def pair(self,a,b,method):
        if not a.text or not b.text:
            self.skip('missing_ja_text' if not a.text else 'missing_zh_text',a,b)
            return
        try:
            pairs.validate(a.text,b.text)
        except ValueError:
            self.skip('invalid_language_or_text',a,b)
            return
        self.accepted.append((a.text,b.text))
        self.methods[method]+=1

    def finish(self,game,preview,db):
        n=len(self.accepted)
        if not max(self.ja,self.zh):
            raise ValueError('文件中没有对白记录')
        stats={}
        inserted=0
        if n and not preview:
            inserted=pairs.save(game,self.accepted,db,stats=stats)
        return dict(preview=preview,ja_total=self.ja,zh_total=self.zh,matched=n,
                    coverage=round(n/max(self.ja,self.zh),6),by_method=dict(self.methods),
                    unmatched_ja=self.ja-n,unmatched_zh=self.zh-n,
                    conflicts=self.conflicts,reasons=dict(self.reasons),issues=self.samples,
                    inserted=inserted,duplicates=stats.get('duplicates',0),
                    ambiguous_insertions=stats.get('ambiguous',0))



def align(japanese,chinese,report):
    """Never substitute line order for an absent or conflicting voice match."""
    report.ja,report.zh=len(japanese),len(chinese)
    indexes=[defaultdict(list),defaultdict(list)]
    shapes=[defaultdict(list),defaultdict(list)]
    unsafe=set()
    for side,lines in enumerate((japanese,chinese)):
        for r in lines:
            shapes[side][r.scene].append((r.voice,r.line))
            if r.error or not r.text:
                unsafe.add(r.scene)
            if r.voice:
                anchor=('voice',r.voice)
            elif r.scene and r.line is not None:
                anchor=('scene_line',r.scene,r.line)
            elif r.scene:
                anchor=('scene_order',r.scene,r.ordinal)
            else:
                report.skip(r.error or 'no_anchor',r if side==0 else None,r if side else None)
                continue
            indexes[side][anchor].append(r)
    unsafe.update(scene for scene,shape in shapes[0].items() if shape!=shapes[1].get(scene))
    for anchor in dict.fromkeys([*indexes[0],*indexes[1]]):
        ja,zh=indexes[0].get(anchor,[]),indexes[1].get(anchor,[])
        a,b=ja[0] if ja else None,zh[0] if zh else None
        kind=anchor[0]
        if len(ja)>1 or len(zh)>1:
            report.skip('duplicate_'+kind,a,b,True)
        elif not a or not b:
            report.skip('missing_ja' if not a else 'missing_zh',a,b)
        elif a.error or b.error:
            report.skip(a.error or b.error,a,b,True)
        elif kind=='scene_order' and a.scene in unsafe:
            report.skip('misaligned_scene',a,b,True)
        else:
            report.pair(a,b,kind)


def import_files(game,files,preview=False,db=None):
    if not isinstance(game,str) or not game or type(preview)!=bool:
        raise ValueError('无效游戏或 preview')
    if not isinstance(files,list) or len(files) not in (1,2):
        raise ValueError('需要一份对照表或两份 TXT 脚本')
    report=Report()
    scripts={}
    total=0
    for f in files:
        if not isinstance(f,dict) or set(f)-{'name','content','lang','scene'}:
            raise ValueError('文件字段错误')
        name=f.get('name')
        if not isinstance(name,str) or not name or len(name)>255 or any(x in name for x in ('/','\\',':','\0')):
            raise ValueError('只接受文件名和内容，不读取路径')
        raw=f.get('content')
        if not isinstance(raw,str) or '\x00' in raw or '\ufffd' in raw:
            raise ValueError('请提供正确解码的文件内容')
        total+=len(raw.encode('utf8'))
        if total>64*1024*1024:
            raise ValueError('文件内容过大')
        text=raw.removeprefix('\ufeff')
        ext=PurePath(name).suffix.lower()
        if len(files)==1 and ext in ('.csv','.tsv','.json'):
            rows=list(table(text,ext))
            counts=Counter(k for _,_,k in rows if k)
            reported=set()
            report.ja=report.zh=len(rows)
            for a,b,k in rows:
                if k and counts[k]>1:
                    if k not in reported:
                        report.skip('duplicate_id',a,b,True)
                        reported.add(k)
                    continue
                report.pair(a,b,'direct')
        elif len(files)==2 and ext=='.txt':
            lang=f.get('lang')
            if lang not in ('ja','zh') or lang in scripts:
                raise ValueError('请分别标记 ja 和 zh 脚本')
            scripts[lang]=list(script(text,column(f.get('scene','')) or file_scene(name,lang)))
            if len(scripts[lang])>LIMIT:
                raise ValueError('脚本行数超限')
        else:
            raise ValueError('支持 TSV、CSV、JSON 或成对 TXT')
    if scripts:
        align(scripts['ja'],scripts['zh'],report)
    return report.finish(game,preview,pairs.DB if db is None else db)
