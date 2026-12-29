"""On-demand Japanese OCR. Only captures a named game's client, never the desktop."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from learning import PROFILES, SENREN, SPEAKERS, targets, remember, speaker_header, vocabulary
import json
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
TARGETS=targets(json.loads((HERE/"games.json").read_text("utf-8-sig")))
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
for line in (HERE/"words.tsv").read_text("utf-8-sig").splitlines():
    if line.strip():
        word,kana,meaning=line.split("\t")
        lexicon[word]=(kana,meaning)
        lexicon.setdefault(kana,(kana,meaning))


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
        if game=="amagami_psp":
            title=c.create_unicode_buffer(512)
            u.GetWindowTextW(h,title,len(title))
            if "ULJS00339" not in title.value.upper().replace("-",""):
                continue
        candidates.append((h==foreground,box.right*box.bottom,h,box.bottom,game,pid))
    if not candidates:
        raise ValueError("未找到支持的游戏，请还原窗口。PSP 需标题含 ULJS00339。")
    if len({x[-1] for x in candidates})>1 and not max(candidates)[0]:
        raise ValueError("多个游戏正在运行，请切回目标游戏按快捷键。")
    return max(candidates)[2:]


def recognize(lang="ja",wide=False):
    h,height,game,pid=game_window()
    if pid_for(h)!=pid or TARGETS.get(path_for(pid))!=game:
        raise ValueError("游戏窗口已改变，请再试一次。")
    area="wide" if wide else ("default" if game==SENREN else "standard")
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
    lines=[]
    for line in out.splitlines():
        value,*parts=line.split("\t")
        speaker=speaker_header(game,value) if not lines else None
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
    if not lines:
        raise ValueError("没读到对白，请等待文字显示完整再试。")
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
    return SPEAKERS.get(last_game,{}).get(word) or lexicon.get(word)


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


def lookup(word):
    word=word.strip()
    if not word:return
    entry.delete(0,"end")
    entry.insert(0,word)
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
    for line in lines:
        for token in line["tokens"]:
            if token not in lexicon and token.endswith(("は","が","を","に","で","も")) and token[:-1] in lexicon:
                token=token[:-1]
            if token not in choices:choices.append(token)
    for i,word in enumerate(choices[:12]):
        b=button(tokens,word[:8],lambda t=word:lookup(t))
        b.grid(row=i//4,column=i%4,sticky="ew",padx=2,pady=2)
        b.bind("<Enter>",lambda e,t=word:lookup(t))
    status.config(text="悬停词块查词，或用鼠标选中识别出的文字。" if lines else "请先让游戏显示完整的日文对白。")
    if lines and not any("ぁ" <= ch <= "ヿ" for line in lines for ch in line["text"]):
        status.config(text="未检测到假名。请确认画面显示的是日语。")
    result.config(text="仅点击「有道日汉」时向有道发送输入框中的词。")


def pair_hint(same_source,has_japanese,last_japanese_failed,chinese_already_read):
    if not same_source or not has_japanese:
        return "仅显示中文。请先读日文，再读同句中文。"
    if last_japanese_failed:
        return "日文未更新，请按 Alt + F8 重读。"
    if chinese_already_read:
        return "日文可能是上一句，请按 Alt + F8 重读。"
    return "请确认中日文是否为同一句。"


def display(source,lang,lines):
    global last_game,last_source,jp_failed,cn_read
    busy.clear()
    game=source[0]
    changed=source!=last_source
    last_game=game
    last_source=source
    heading.config(text=PROFILES[game][0]+"   /   中日学习")
    hint.config(text=PROFILES[game][2])
    stamp=datetime.now().strftime("%H:%M:%S")
    cn.delete("1.0","end")
    if lang=="ja":
        jp_failed=cn_read=False
        translation.config(text="中文 · 保持同一句切到中文，再按 Alt + F7。")
        show_lines(lines)
        jp.config(text="日文   "+stamp)
    else:
        if changed:
            show_lines([])
            jp.config(text="日文 · 尚未读取")
        translation.config(text="中文   "+stamp)
        cn.insert("end","\n".join(x["text"] for x in lines))
        if changed:
            jp_failed=cn_read=False
        has_jp=bool(text.get("1.0","end").strip())
        if has_jp and (jp_failed or cn_read):
            jp.config(text="日文 · 未更新" if jp_failed else "日文 · 可能是上一句")
        status.config(text=pair_hint(not changed,has_jp,jp_failed,cn_read))
        cn_read=True
    # Keep the game focused, including when the helper is minimized.


def button(parent,title,fn):
    return tk.Button(parent,text=title,command=fn,bg=PANEL,fg=FG,activebackground="#53507c",
                     activeforeground=FG,relief="flat",font=("Microsoft YaHei UI",10),cursor="hand2",padx=7,pady=5)


def selected(event):
    if text.tag_ranges("sel"):
        lookup(text.get("sel.first","sel.last"))


def main():
    global root,status,entry,text,result,tokens,heading,hint,expanded,translation,jp,notice,cn
    u.SetThreadDpiAwarenessContext(-4)
    root=tk.Tk()
    root.title("中日学习 · Galgame")
    root.iconbitmap(str(HERE/"icon_custom_q.ico"))
    root.config(bg=BG,padx=20,pady=16)
    root.minsize(490,540)
    def label(title,size=10,color=FG):
        widget=tk.Label(root,text=title,bg=BG,fg=color,anchor="w",justify="left",wraplength=515,font=("Microsoft YaHei UI",size))
        widget.pack(fill="x",pady=4)
        return widget
    heading=label("中日学习   /   自动匹配游戏",15,ROSE)
    hint=label("《千恋＊万花》按 J 看日文，按 C 看中文。其他游戏用自身语言设置。")
    label("① 等台词显示完整，读取日文。② 悬停词块或选中文字。",10,DIM)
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
    translation=label("中文 · 保持同一句切到中文，再按 Alt + F7。",10,DIM)
    cn=tk.Text(root,height=2,width=38,bg=PANEL,fg=FG,insertbackground=FG,wrap="char",font=("Microsoft YaHei UI",11),relief="flat",padx=10,pady=6)
    cn.pack(fill="both",expand=True,pady=4)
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
    notice=label("只读取游戏窗口。关闭助手即释放快捷键。",9,DIM)
    result.config(text="可手动输入日语。仅点「有道日汉」时联网查询该词。")
    root.after(100,lambda:threading.Thread(target=hotkey,daemon=True).start())
    root.mainloop()


if __name__=="__main__":
    main()
