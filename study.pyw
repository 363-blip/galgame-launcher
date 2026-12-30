"""On-demand Japanese OCR. Only captures a named game's client, never the desktop."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from learning import ClipboardChannel, PROFILES, SPEAKERS, targets, remember, speaker_header, vocabulary
import json
import re
import time
import pairs
import study_config
from readings import Readings, explain
from datetime import datetime
import sqlite3
import subprocess
import threading
import tkinter as tk
from urllib.parse import quote
import webbrowser
from scaling import u,k,pid_for,path_for,windows
u.IsWindowVisible.argtypes=[w.HWND]

HERE=Path(__file__).resolve().parent
import compatibility as compat
import launcher_tools
games=launcher_tools.read_library(HERE/"games.json")
PSP_IDS={g["id"]:g.get("psp_id") or compat.profile(g).get("psp_id","") for g in games if compat.is_psp(g)}
def config_stamp():
    try:
        info=study_config.CONFIG.stat()
        return info.st_mtime_ns,info.st_size,info.st_ino
    except OSError:
        return None


CONFIG_STAMP=config_stamp()
CONFIG_ERROR=False
try:
    CONFIGS=study_config.get(games)
    PROFILES=study_config.profiles(games,CONFIGS)
    TARGETS=targets(games,PROFILES)
except (OSError,ValueError,TypeError,RecursionError):
    # Malformed settings never activate a listener or disable the original OCR.
    CONFIG_ERROR=True
    CONFIGS={}
    TARGETS=targets(games)
dictionary=Readings(games)
last_game=None
last_source=None
jp_failed=False
cn_read=False
u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,c.c_int]
BG="#17172a"
PANEL="#292943"
FG="#f8f6ff"
DIM="#c3c5dd"
ROSE="#ffabc9"
busy=threading.Event()
lexicon={}
reverse={}
for line in (HERE/"words.tsv").read_text("utf-8-sig").splitlines():
    if line.strip():
        word,kana,meaning=line.split("\t")
        lexicon[word]=(kana,meaning)
        for part in re.split("[、，；/]",meaning):
            label=part.split("（")[0].strip()
            if label:reverse.setdefault(label,[]).append(word)
        lexicon.setdefault(kana,(kana,meaning))


# Index only multi-character glossary entries for hover. Single characters
# require an explicit selection to avoid fragmenting names and compounds.
cn_index={}
for label in reverse:
    if len(label)>=2:
        cn_index.setdefault(label[0],[]).append(label)
for labels in cn_index.values():
    labels.sort(key=len,reverse=True)
cn_words={}


def chinese_spans(line):
    pos=0
    while pos<len(line):
        hit=next((w for w in cn_index.get(line[pos],()) if line.startswith(w,pos)),None)
        if hit:
            yield pos,hit
            pos+=len(hit)
        else:
            pos+=1


def show_chinese(value):
    for tag in cn_words:
        cn.tag_delete(tag)
    cn_words.clear()
    cn.delete("1.0","end")
    if not value:return
    cn.insert("end",value)
    for start,word in chinese_spans(value):
        tag=f"zh_{start}"
        cn_words[tag]=word
        cn.tag_add(tag,f"1.0+{start}c",f"1.0+{start+len(word)}c")
        cn.tag_config(tag,underline=True)


def game_window():
    # The helper may be in front; find the real game surface by its process.
    u.SetThreadDpiAwarenessContext(-4)
    candidates=[]
    foreground=u.GetForegroundWindow()
    for h,pid in windows():
        if not u.IsWindowVisible(h) or u.IsIconic(h):
            continue
        box=w.RECT()
        if not u.GetClientRect(h,c.byref(box)) or box.right<480 or box.bottom<260:
            continue
        game=TARGETS.get(path_for(pid))
        if not game:
            continue
        if game in PSP_IDS:
            title=c.create_unicode_buffer(512)
            u.GetWindowTextW(h,title,len(title))
            if not PSP_IDS[game] or PSP_IDS[game] not in title.value.upper().replace("-",""):
                continue
        candidates.append((h==foreground,box.right*box.bottom,h,box.bottom,game,pid))
    if not candidates:
        raise ValueError("未找到支持的游戏，请还原窗口。PSP 需匹配游戏编号。")
    if len({x[-1] for x in candidates})>1 and not max(candidates)[0]:
        raise ValueError("多个游戏正在运行，请切回目标游戏按快捷键。")
    return max(candidates)[2:]


def dialogue_lines(game,lang,out,ocr=False):
    lines=[]
    for line in out.splitlines():
        if ocr:
            value,*parts=line.split("\t")
        else:
            value,parts=line,[]
        speaker=speaker_header(game,value) if ocr and not lines else None
        if speaker:
            header,names,value=speaker
            lines.append(dict(text=header,tokens=names if lang=="ja" else []))
            if not value:
                continue
            # OCR may combine the header and dialogue. Drop the old name fragments.
            parts=[word for word in parts if word in value]
        if lang=="zh":
            lines.append(dict(text=value,tokens=[]))
            continue
        # Prefer whole dictionary words, keeping Windows tokens for unknown terms.
        known=sorted((word for word in lexicon if len(word)>1 and word in value),
                     key=lambda word:(value.find(word),-len(word)))
        labels=[]
        for word in known+parts:
            if word and not any(word in longer for longer in labels):
                labels.append(word)
        lines.append(dict(text=value,tokens=labels))
    return lines


def recognize(lang="ja",wide=False):
    h,height,game,pid=game_window()
    if pid_for(h)!=pid or TARGETS.get(path_for(pid))!=game:
        raise ValueError("游戏窗口已改变，请再试一次。")
    area="wide" if wide else compat.GAMES.get(game,{}).get("ocr","standard")
    proc=subprocess.run([str(HERE/"Dialogue.exe"),str(h),str(height),lang,area],
                        capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=7)
    if proc.returncode:
        raise ValueError("无法读取游戏窗口。请等画面稳定后再试。")
    out=proc.stdout.decode("utf8").strip()
    problems={"BLANK":"游戏渲染画面是空白的。请还原窗口并等画面出现。",
              "NO_ENGINE":"Windows 缺少对应语言的 OCR 组件。",
              "NO_TEXT":"对白区没有读到文字。请等文字显示完整，或试试扩大范围。"}
    if out in problems:
        raise ValueError(problems[out])
    lines=dialogue_lines(game,lang,out,ocr=True)
    if not lines:
        raise ValueError("没读到对白，请等待文字显示完整再试。")
    if pid_for(h)!=pid or TARGETS.get(path_for(pid))!=game:
        raise ValueError("读取期间目标改变，请重试。")
    return (game,pid,h),lines


def capture(lang,wide):
    try:
        source,lines=recognize(lang,wide)
        root.after(0,display,source,lang,lines)
    except subprocess.TimeoutExpired:
        root.after(0,failed,"读取超时，请等台词显示完整后重试。",lang)
    except Exception as exc:
        root.after(0,failed,str(exc)[:140],lang)


def failed(message,lang="ja"):
    global jp_failed
    invalidate()
    translation.config(text="中文 · 上次结果，未更新")
    if lang=="ja":
        jp_failed=True
        if text.get("1.0","end").strip():
            jp.config(text="日文 · 未更新，本栏为上次结果")
    busy.clear()
    status.config(text=message)
    result.config(text="识别失败，已有内容没有更新。")


def request_capture(lang="ja"):
    if busy.is_set():
        return
    busy.set()
    status.config(text="正在本机读取游戏对白…")
    threading.Thread(target=capture,args=(lang,expanded.get()),daemon=True).start()


def hotkey():
    actions={31:("Alt + F8",0x4001,0x77,request_capture),
             32:("",0x4003,0x77,request_capture),
             33:("Alt + F7",0x4001,0x76,lambda:request_capture("zh")),
             35:("Alt + F6",0x4001,0x75,switch_view),
             34:("Alt + F9",0x4001,0x78,star)}
    active=[]
    missing=[]
    for key,(name,mods,code,_) in actions.items():
        if u.RegisterHotKey(None,key,mods,code):
            active.append(key)
        elif name:
            missing.append(name)
    if missing:
        root.after(0,lambda:notice.config(text="、".join(missing)+" 已占用，请点击对应按钮。"))
    if not active:
        return
    msg=w.MSG()
    try:
        while u.GetMessageW(c.byref(msg),None,0,0)>0:
            if msg.message==0x0312 and msg.wParam in active:
                root.after(0,actions[msg.wParam][3])
    finally:
        for key in active:
            u.UnregisterHotKey(None,key)


def dictionary_entry(word):
    known=SPEAKERS.get(last_game,{}).get(word)
    if known:return known
    if any(word in scope for scope in SPEAKERS.values()):
        return None
    if word in lexicon:return lexicon[word]
    for item in current_words.values():
        if item[1]==word:return explain(item,lexicon)
    if len(word)<=36:
        items=dictionary.parse(word)
        if len(items)==1 and items[0][1]==word:
            return explain(items[0],lexicon)
    return None


def star():
    word=entry.get().strip()
    kana,meaning=dictionary_entry(word) or ("","")
    try:
        saved=remember(word,kana,meaning,text.get("1.0","end").strip(),PROFILES[last_game][0] if last_game else "")
        status.config(text=word+(" · 已收藏" if saved else " · 已在生词本中"))
    except (ValueError, sqlite3.Error) as exc:
        status.config(text=str(exc))


def notebook():
    win=tk.Toplevel(root,bg=BG)
    win.title("生词本 · 本机保存")
    view=tk.Text(win,width=49,height=20,wrap="char",font=("Meiryo",11),bg=PANEL,fg=FG,padx=15,pady=15)
    view.pack(fill="both",expand=True)
    view.tag_config("word",foreground=ROSE)
    try:
        rows=vocabulary()
    except sqlite3.Error as exc:
        view.insert("end","生词本暂时无法读取："+str(exc))
        return
    if not rows:
        view.insert("end","悬停词块后按 Alt + F9 或点「收藏」。")
    for term,kana,meaning,example,game,added in rows:
        view.insert("end",term+"   "+kana+"   "+meaning+"\n","word")
        view.insert("end",example+"\n"+game+"   "+added[:10]+"\n\n")
    view.config(state="disabled")


def lookup(word,context=None):
    word=word.strip()
    if not word:return
    entry.delete(0,"end")
    entry.insert(0,word)
    if context and not any(word in scope for scope in SPEAKERS.values()):
        item=explain(context,lexicon)
    else:
        item=dictionary_entry(word)
    if item:
        reading="   〔"+item[0]+"〕" if item[0] else ""
        result.config(text=word+reading+"\n"+item[1])
    else:
        result.config(text="本地小词表未收录，可选中更短的词或点「有道日汉」。")


def online():
    word=entry.get().strip()
    if word: webbrowser.open("https://www.youdao.com/result?word="+quote(word[:64],safe="")+"&lang=ja")


def show_lines(lines):
    entry.delete(0,"end")
    text.delete("1.0","end")
    for child in tokens.winfo_children():child.destroy()
    text.insert("end","\n".join(x["text"] for x in lines))
    choices=[]
    for name in current_words:
        text.tag_delete(name)
    current_words.clear()
    sentence="\n".join(x["text"] for x in lines)
    for item in dictionary.parse(sentence):
        start,word,reading,base,kind=item
        tag="word_"+str(start)
        current_words[tag]=item
        text.tag_add(tag,f"1.0+{start}c",f"1.0+{start+len(word)}c")
        if kind not in ("助詞","助動詞","記号") and word not in choices:
            choices.append(word)
    local_choices=choices
    choices=[]
    for line in lines:
        for token in line["tokens"]:
            if token not in lexicon and token.endswith(("は","が","を","に","で","も")) and token[:-1] in lexicon:
                token=token[:-1]
            if token not in choices:choices.append(token)
    choices=list(dict.fromkeys([w for w in choices if w in lexicon and len(w)>1]+local_choices+choices))
    for i,word in enumerate(choices[:12]):
        b=button(tokens,word[:8],lambda t=word:lookup(t))
        b.grid(row=i//4,column=i%4,sticky="ew",padx=2,pady=2)
        b.bind("<Enter>",lambda e,t=word:lookup(t))
    status.config(text="悬停日文或词块查词，也可悬停带下划线的中文看词典候选。" if lines else "请先让游戏显示完整的日文对白。")
    if lines and not any("ぁ" <= ch <= "ヿ" for line in lines for ch in line["text"]):
        status.config(text="未检测到假名。请确认画面显示的是日语。")
    result.config(text="选中中文可查词典候选。只有点「有道日汉」才会联网。")


def pair_hint(same_source,has_japanese,last_japanese_failed,chinese_already_read):
    if not same_source or not has_japanese:
        return "仅显示中文。请先读日文，再读同句中文。"
    if last_japanese_failed:
        return "日文未更新，请按 Alt + F8 重读。"
    if chinese_already_read:
        return "日文可能是上一句，请按 Alt + F8 重读。"
    return "请确认中日文是否为同一句。"


def display(source,lang,lines):
    global last_game,last_source,jp_failed,cn_read,manual_candidate
    previous=current_read
    manual_candidate=None
    if (previous and previous[0]==source and previous[1]!=lang and not pair_source
            and time.monotonic()-previous[3] <= 60):
        manual_candidate=previous
    busy.clear()
    game=source[0]
    changed=source!=last_source
    if lang=="zh" and pair_source:
        # A match returned from the library belongs only to that snapshot.
        changed=True
    last_game=game
    last_source=source
    heading.config(text=PROFILES[game][0]+"   /   中日学习")
    hint.config(text=PROFILES[game][2])
    stamp=datetime.now().strftime("%H:%M:%S")
    if lang=="ja":
        show_chinese("")
        jp_failed=cn_read=False
        translation.config(text="中文 · 保持同一句切到中文，再按 Alt + F7。")
        show_lines(lines)
        jp.config(text="日文   "+stamp)
    else:
        if changed:
            show_lines([])
            jp.config(text="日文 · 尚未读取")
        translation.config(text="中文   "+stamp)
        show_chinese("\n".join(x["text"] for x in lines))
        if changed:
            jp_failed=cn_read=False
        has_jp=bool(text.get("1.0","end").strip())
        if has_jp and (jp_failed or cn_read):
            jp.config(text="日文 · 未更新" if jp_failed else "日文 · 可能是上一句")
        status.config(text=pair_hint(not changed,has_jp,jp_failed,cn_read))
        cn_read=True
    match_read(source,lang,lines)
    # Keep the game focused, including when the helper is minimized.


# The panel is a view of the last requested frame. Never inject game input.
pair_source=None
current_read=None
manual_candidate=None
current_words={}
view_mode=0
view_ready=False
pair_epoch=0


def layout(mode=0):
    global view_mode
    view_mode=mode
    if not view_ready:
        return
    for widget in (jp,text,translation,cn):
        widget.pack_forget()
    for label,box in ((jp,text),(translation,cn)):
        if (label is jp and mode==2) or (label is translation and mode==1):
            continue
        label.pack(before=tokens,fill="x",pady=4)
        box.pack(before=tokens,fill="both",expand=True,pady=4)


def switch_view():
    if busy.is_set():
        return
    if not pair_source or pair_source[0]!=last_source or pair_source[1:]!=contents():
        layout()
        if not current_read or current_read[0]!=last_source or last_game in PSP_IDS:
            status.config(text="请先按画面语言读取对白。")
            return
        _,lang,original,_=current_read
        ja,zh=contents()
        body=dialogue_body(ja if lang=="ja" else zh)
        if pair_source and body==original:
            status.config(text="另一栏已修改。请点「对照库」核对，或重新读取。")
            return
        if not body:
            status.config(text="请先补全对白。")
            return
        # Recheck the edited source column only. A failed read has no source.
        match_read(last_source,lang,[dict(text=body,tokens=[])],edited=True)
        return
    layout((view_mode+1)%3)
    status.config(text="上次读取 · "+("双语","仅日文","仅中文")[view_mode]+" · Alt + F6 切换助手显示")


def contents():
    return text.get("1.0","end").strip(),cn.get("1.0","end").strip()


def present(ja,zh,origin):
    global pair_source
    layout()
    show_lines([dict(text=ja,tokens=[])])
    show_chinese(zh)
    pair_source=(last_source,ja,zh)
    jp.config(text="日文 · "+origin)
    translation.config(text="中文 · "+origin)
    status.config(text="已显示本地对照 · Alt + F6 切换日文、中文、双语。")


def dialogue_body(raw):
    return re.sub(r"^[【〔\[［〖][^】〕\]］〗\n]{1,24}[】〕\]］〗]\s*","",raw).strip()


def match_read(source,lang,lines,edited=False):
    global pair_source,current_read,pair_epoch
    pair_epoch+=1
    pair_source=None
    layout()
    raw="\n".join(x["text"] for x in lines)
    # Remove only an explicit single leading speaker label.
    body=dialogue_body(raw)
    current_read=(source,lang,body,time.monotonic())
    if source[0] in PSP_IDS:
        return
    try:
        pair,state=pairs.lookup(source[0],lang,body)
    except (sqlite3.Error,OSError,ValueError):
        status.config(text="对照库不可用，仍可阅读和查词。")
        return
    if pair:
        present(*pair,"本地对照 · "+datetime.now().strftime("%H:%M:%S"))
    elif state in ("ambiguous","short"):
        if lang=="zh" and not edited:
            show_lines([])
            jp.config(text="日文 · 暂不自动配对")
        status.config(text="短句或有多个译法，请在「对照库」核对候选。")
    elif edited:
        status.config(text="未找到对应原句，请在「对照库」核对或补充。")
    elif lang=="zh" and not text.get("1.0","end").strip():
        status.config(text="没有这句的日文原文。悬停下划线查词，改错字后按 Alt + F6 重查。")


def panel():
    from tkinter import filedialog, messagebox, ttk
    win=tk.Toplevel(root,bg=BG,padx=16,pady=14)
    win.title("本地对照库")
    choices={PROFILES[g][0]:g for g in PROFILES if g not in PSP_IDS}
    game=tk.StringVar(value=PROFILES[last_game][0] if last_game and last_game not in PSP_IDS else "")
    picker=ttk.Combobox(win,values=list(choices),textvariable=game,state="readonly",width=45)
    picker.pack(fill="x",pady=4)
    stamp=pair_epoch
    source=last_source
    def label(s):
        item=tk.Label(win,text=s,bg=BG,fg=FG,justify="left",anchor="w",wraplength=480,font=("Microsoft YaHei UI",10))
        item.pack(fill="x",pady=6)
        return item
    label("只保存你核对过的同一句。请修正 OCR 错字，去掉角色名。")
    def box(title):
        label(title)
        t=tk.Text(win,height=3,width=44,font=("Meiryo",11),wrap="char",bg=PANEL,fg=FG,insertbackground=FG)
        t.pack(fill="both",expand=True)
        return t
    a=box("日文原句")
    b=box("对应中文")
    info=label("支持 UTF-8 TSV，日文在前，中文在后，每行一对。")
    listing=tk.Listbox(win,height=4,bg=PANEL,fg=FG,exportselection=False)
    candidates=[]
    def fill(ja,zh):
        for t,line in ((a,ja),(b,zh)):
            t.delete("1.0","end")
            t.insert("end",line)
    def clear(*args):
        fill("","")
        candidates.clear()
        listing.pack_forget()
        info.config(text="请确认游戏名称后再导入或录入。")
    picker.bind("<<ComboboxSelected>>",clear)
    if current_read and source and source[0] in choices.values():
        _,lang,value,read_at=current_read
        ja,zh=contents()
        if pair_source is None:
            # The other capture is only a draft, never an automatic translation.
            pending=""
            if manual_candidate and time.monotonic()-manual_candidate[3] <= 60:
                pending=manual_candidate[2]
                info.config(text="另一栏是上次读取的候选，请确认两栏为同一句。")
            value=dialogue_body(ja if lang=="ja" else zh)
            ja,zh=(value,pending) if lang=="ja" else (pending,value)
        fill(ja,zh)
        try:
            candidates.extend(pairs.candidates(source[0],lang,value))
        except (sqlite3.Error,OSError):
            info.config(text="读取对照库失败，普通查词仍可用。")
        if candidates:
            listing.pack(fill="x",pady=5)
            for j,z in candidates:
                listing.insert("end",j[:25]+"  /  "+z[:25])
            listing.bind("<<ListboxSelect>>",lambda e:fill(*candidates[listing.curselection()[0]]) if listing.curselection() else None)
            info.config(text="选中一条候选，核对后确认显示。")
    row=tk.Frame(win,bg=BG)
    row.pack(fill="x",pady=5)
    def job(action):
        g=choices.get(game.get())
        if not g:
            info.config(text="先选游戏。")
            return
        ja,zh=(v.get("1.0","end").strip() for v in (a,b))
        try:
            if action=="import":
                path=filedialog.askopenfilename(parent=win,filetypes=[("日文和中文两列","*.tsv *.txt")])
                if not path or not messagebox.askyesno("确认游戏",f"将对照表导入《{game.get()}》？",parent=win):
                    return
                if Path(path).stat().st_size>64*1024*1024:
                    raise ValueError("请将文件拆分至每份 64 MB 以内。")
                for child in row.winfo_children():
                    child.config(state="disabled")
                picker.config(state="disabled")
                info.config(text="正在本地导入，请稍候…")
                def finish(note):
                    if not win.winfo_exists():return
                    for child in row.winfo_children():child.config(state="normal")
                    picker.config(state="readonly")
                    info.config(text=note)
                def load():
                    try:
                        count=pairs.import_file(g,path)
                        note=f"新增 {count} 对。回游戏后重新读取。"
                    except (OSError,sqlite3.Error,ValueError,pairs.csv.Error) as exc:
                        note="导入未完成 · "+str(exc)[:120]
                    root.after(0,finish,note)
                threading.Thread(target=load,daemon=True).start()
                return
            if action=="remove":
                if ja and zh and messagebox.askyesno("删除本地对照","仅删除库里的这一对？",parent=win):
                    ok=pairs.remove(g,ja,zh)
                    if ok and last_game==g:
                        invalidate()
                    info.config(text="已删除，请重新读取。" if ok else "未找到这一对。")
                return
            pairs.validate(ja,zh)
            if not messagebox.askyesno("确认同一句",f"保存到《{game.get()}》？\n\n{ja[:160]}\n\n{zh[:160]}",parent=win):
                return
            pairs.save(g,[(ja,zh)])
            if current_read and source and source==last_source and g==last_game and stamp==pair_epoch and not busy.is_set():
                present(ja,zh,"手动确认")
                win.destroy()
            else:
                info.config(text="已保存到本地。读取同一句时即可调用。")
        except (OSError,sqlite3.Error,ValueError) as exc:
            info.config(text=str(exc)[:125])
    for title,action in (("确认同句","save"),("导入 TSV","import"),("删除此对","remove")):
        button(row,title,lambda act=action:job(act)).pack(side="left",padx=3)


def invalidate():
    global pair_source,current_read,pair_epoch,manual_candidate
    pair_epoch+=1
    current_read=pair_source=manual_candidate=None
    layout()


def hover_text(event):
    if text.tag_ranges("sel"):
        return
    index=text.index(f"@{event.x},{event.y}")
    for name in text.tag_names(index):
        if name.startswith("word_") and name in current_words:
            if entry.get()!=current_words[name][1]:
                lookup(current_words[name][1],current_words[name])
            break


def chinese_lookup(event,hover=False):
    if hover:
        if cn.tag_ranges("sel"):return
        tags=cn.tag_names(cn.index(f"@{event.x},{event.y}"))
        tag=next((t for t in tags if t in cn_words),None)
        if not tag:return
        query=cn.get(tag+".first",tag+".last")
        if cn_words[tag]!=query:return
        if entry.get()==reverse[query][0] and str(result.cget("text")).startswith("词典候选"):return
    else:
        if not cn.tag_ranges("sel"):return
        query=cn.get("sel.first","sel.last").strip()
    hits=reverse.get(query,[])
    if hits:
        lookup(hits[0])
        result.config(text="词典候选 · 非原文  "+" / ".join(w+"〔"+lexicon[w][0]+"〕" for w in hits[:4]))
    elif query:
        result.config(text="未收录该中文词，请缩短选区。不会整句回译。")



def button(parent,title,fn):
    return tk.Button(parent,text=title,command=fn,bg=PANEL,fg=FG,activebackground="#53507c",
                     activeforeground=FG,relief="flat",font=("Microsoft YaHei UI",10),cursor="hand2",padx=7,pady=5)


def selected(event):
    if text.tag_ranges("sel"):
        lookup(text.get("sel.first","sel.last"))


def identify_foreground(hwnd):
    if not hwnd or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
        return None
    pid=pid_for(hwnd)
    gid=TARGETS.get(path_for(pid)) if pid else None
    if gid and gid not in PSP_IDS:
        return gid,pid,hwnd
    return None


def receive_clipboard(source,lang,raw):
    lines=dialogue_lines(source[0],lang,raw)
    if lines:
        display(source,lang,lines)
        notice.config(text="剪贴板 · "+PROFILES[source[0]][0]+" · 仅显示最近收到的文本")


def start_clipboard():
    if not any(c['source']=='clipboard' and c['mode']!='off' for c in CONFIGS.values()):
        return
    u.GetClipboardSequenceNumber.restype=w.DWORD
    def read_text():
        if u.IsClipboardFormatAvailable(13):
            return root.clipboard_get()
        return ''
    channel=ClipboardChannel(CONFIGS,u.GetClipboardSequenceNumber,u.GetForegroundWindow,
                             identify_foreground,read_text,receive_clipboard,time.monotonic)
    notice.config(text="剪贴板已启用 · 仅接收目标游戏前台时的新文本。")
    def poll():
        try:
            if CONFIG_STAMP is None or config_stamp()!=CONFIG_STAMP:
                channel.reset()
                notice.config(text="配置已更改，监听已停止。请重新打开学习助手。")
                return
            channel.tick(busy.is_set())
        except (tk.TclError,OSError,ValueError,RuntimeError):
            channel.reset()
            notice.config(text="未能接收剪贴板，请重新复制对白。")
        root.after(120,poll)
    poll()


def main():
    global view_ready
    global root,status,entry,text,result,tokens,heading,hint,expanded,translation,jp,notice,cn
    u.SetThreadDpiAwarenessContext(-4)
    root=tk.Tk()
    root.title("中日学习 · Galgame")
    root.iconbitmap(str(HERE/"icon_custom_q.ico"))
    root.config(bg=BG,padx=20,pady=16)
    root.minsize(530,690)
    def label(title,size=10,color=FG):
        widget=tk.Label(root,text=title,bg=BG,fg=color,anchor="w",justify="left",wraplength=515,font=("Microsoft YaHei UI",size))
        widget.pack(fill="x",pady=4)
        return widget
    heading=label("中日学习   /   自动匹配游戏",15,ROSE)
    hint=label("《千恋＊万花》按 J / C。其他游戏可在助手切换已配对的原句。")
    label("按画面语言读取。悬停日文查词，悬停带下划线的中文看词典候选。",10,DIM)
    row=tk.Frame(root,bg=BG)
    row.pack(fill="x",pady=6)
    go=button(row,"读日文   Alt + F8",request_capture)
    go.config(bg="#844472")
    go.pack(side="left",expand=True,fill="x")
    button(row,"读中文   Alt + F7",lambda:request_capture("zh")).pack(side="left",expand=True,fill="x",padx=5)
    expanded=tk.BooleanVar(value=False)
    tk.Checkbutton(row,text="扩大范围",variable=expanded,bg=BG,fg=FG,selectcolor=PANEL,
                   activebackground=PANEL,activeforeground=FG).pack(side="right")
    status=label("按需识别 · 不会自动翻译或推进剧情。",10,DIM)
    jp=label("日文 · 尚未读取",9,ROSE)
    text=tk.Text(root,height=3,width=38,bg=PANEL,fg=FG,insertbackground=FG,
                 font=("Meiryo",12),wrap="char",relief="flat",padx=10,pady=9)
    text.pack(fill="both",expand=True,pady=6)
    text.bind("<ButtonRelease-1>",selected)
    text.bind("<Motion>",hover_text)
    translation=label("中文 · 保持同一句切到中文，再按 Alt + F7。",10,DIM)
    cn=tk.Text(root,height=2,width=38,bg=PANEL,fg=FG,insertbackground=FG,wrap="char",font=("Microsoft YaHei UI",11),relief="flat",padx=10,pady=6)
    cn.pack(fill="both",expand=True,pady=4)
    cn.bind("<ButtonRelease-1>",chinese_lookup)
    cn.bind("<Motion>",lambda event:chinese_lookup(event,True))
    tokens=tk.Frame(root,bg=BG)
    tokens.pack(fill="x")
    for i in range(4):tokens.columnconfigure(i,weight=1,uniform="token")
    row=tk.Frame(root,bg=BG)
    row.pack(fill="x",pady=(12,2))
    entry=tk.Entry(row,font=("Meiryo",12),bg=PANEL,fg=FG,insertbackground=FG,relief="flat")
    entry.pack(side="left",fill="both",expand=True)
    entry.bind("<Return>",lambda e:lookup(entry.get()))
    button(row,"本地查词",lambda:lookup(entry.get())).pack(side="left",padx=4)
    button(row,"有道日汉",online).pack(side="left")
    result=label("",11,ROSE)
    row=tk.Frame(root,bg=BG)
    row.pack(fill="x",pady=5)
    button(row,"收藏   Alt + F9",star).pack(side="left")
    button(row,"生词本",notebook).pack(side="left",padx=6)
    button(row,"切换  Alt + F6",switch_view).pack(side="left")
    button(row,"对照库",panel).pack(side="right")
    view_ready=True
    notice=label("只读取游戏窗口。关闭助手即释放快捷键。",9,DIM)
    result.config(text="可手动输入日语。仅点「有道日汉」时联网查询该词。")
    if CONFIG_ERROR:
        notice.config(text="学习配置不可用，仅保留默认 OCR。")
    root.after(100,lambda:threading.Thread(target=hotkey,daemon=True).start())
    start_clipboard()
    root.mainloop()


if __name__=="__main__":
    main()
