"""Read-only MeCab/NAIST-style pronunciation lookup using a local installed dictionary."""
from contextlib import ExitStack
from functools import lru_cache
import mmap
from pathlib import Path
import re
import struct

JP = re.compile('[一-龯ぁ-んァ-ヶ々ー]+')


def hira(s):
    return ''.join(chr(ord(c)-96) if 'ァ' <= c <= 'ヶ' else c for c in s)


class Readings:
    def __init__(self, games):
        self.paths = [Path(g['workdir'])/'dic' for g in games
                      if g.get('workdir') and (Path(g['workdir'])/'dic'/'sys.dic').is_file()]

    def _open(self, stack):
        folder = next((p for p in self.paths if (p/'sys.dic').is_file()), None)
        if folder is None:
            raise FileNotFoundError
        def load(name):
            f = stack.enter_context((folder/name).open('rb'))
            return stack.enter_context(mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ))
        b = load('sys.dic')
        _,version,kind,count,ls,rs,ds,ts,fs,_ = struct.unpack_from('<10I',b)
        if (version != 102 or kind or ts != count*16 or ds%8 or
                72+ds+ts+fs != len(b) or not b[40:72].startswith(b'SHIFT-JIS')):
            raise ValueError('Unsupported dictionary')
        m = load('matrix.bin')
        dims = struct.unpack_from('<HH',m)
        if dims != (ls,rs) or len(m) != 4+ls*rs*2:
            raise ValueError('Unexpected connection matrix')
        def cost(prev, nxt):
            if not (0 <= prev < ls and 0 <= nxt < rs):
                raise ValueError
            return struct.unpack_from('<h',m,4+2*(prev+ls*nxt))[0]
        def node(i):
            if not 0 <= i < ds//8:
                raise ValueError
            return struct.unpack_from('<iI',b,72+8*i)
        def edges(t, start):
            base = node(0)[0]
            for j,ch in enumerate(t[start:start+32],start+1):
                for byte in ch.encode('cp932'):
                    value,parent = node(base+byte+1)
                    if parent != base:
                        return
                    base = value
                value,parent = node(base)
                if parent != base or value >= 0:
                    continue
                total = -value-1
                begin,num = total >> 8, total & 255
                if begin+num > count:
                    raise ValueError
                for i in range(begin,begin+num):
                    left,right,_,score,offset,_ = struct.unpack_from('<HHHhII',b,72+ds+16*i)
                    if offset >= fs:
                        raise ValueError
                    yield j,left,right,score,72+ds+ts+offset
        def details(key):
            end = b.find(b'\0',key,key+1024)
            if end < 0:
                raise ValueError
            fields = b[key:end].decode('cp932').split(',')
            if len(fields)<8:
                raise ValueError
            return hira(fields[7]), fields[6], fields[0]
        return edges,cost,details

    @lru_cache(maxsize=128)
    def parse(self, sentence):
        try:
            with ExitStack() as stack:
                edges,cost,details = self._open(stack)
                out = []
                for match in JP.finditer(sentence[:1000]):
                    t = match.group()
                    states = [{} for _ in range(len(t)+1)]
                    states[0][0] = (0,None)
                    for i in range(len(t)):
                        prev = states[i]
                        if not prev:
                            continue
                        for j,left,right,score,offset in edges(t,i):
                            price,pointer = min(((p+cost(k,left),old) for k,(p,old) in prev.items()),
                                                key=lambda pair: pair[0])
                            price += score
                            if right not in states[j] or price < states[j][right][0]:
                                states[j][right] = price,(i,j,offset,pointer)
                        if not states[i+1]:
                            price,pointer = min(prev.values(),key=lambda pair: pair[0])
                            states[i+1][0] = price+24000,(i,i+1,None,pointer)
                    _,pointer = min(states[-1].items(),key=lambda x:x[1][0]+cost(x[0],0))[1]
                    parts = []
                    while pointer:
                        i,j,pos,pointer = pointer
                        if pos:
                            parts.append((match.start()+i,t[i:j],*details(pos)))
                    out.extend(reversed(parts))
                return tuple(out)
        except (ValueError, OSError, struct.error, OverflowError):
            return ()


def explain(item, lexicon):
    _,word,reading,base,kind = item
    if word in lexicon:
        return lexicon[word]
    meaning = lexicon.get(base,('',''))[1]
    label = kind + (' · 原形 '+base if base not in ('*',word) else '')
    return reading, label+(' · '+meaning if meaning else ' · 本地暂无中文释义')
