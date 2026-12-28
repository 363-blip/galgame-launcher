"""On-demand Japanese OCR. Only captures a named game's client, never the desktop."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from urllib.parse import quote
import webbrowser
from scaling import u,k,pid_for,path_for,windows
u.IsWindowVisible.argtypes=[w.HWND]

HERE=Path(__file__).resolve().parent
TARGET=Path("E:/steam/steamapps/common/SenrenBanka/SenrenBanka.exe")
BG="#17172a"
PANEL="#292943"
FG="#f8f6ff"
DIM="#c3c5dd"
ROSE="#ffabc9"
events=queue.Queue()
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
    best=None
    for h,pid in windows():
        if not u.IsWindowVisible(h) or u.IsIconic(h):
            continue
        box=w.RECT()
        if not u.GetClientRect(h,c.byref(box)) or box.right<500 or box.bottom<260:
            continue
        if path_for(pid)==TARGET:
            if best is None or box.right*box.bottom>best[0]:
                best=(box.right*box.bottom,h,box.bottom)
    if not best:
        raise ValueError("请先打开《千恋＊万花》并还原游戏窗口。")
    return best[1:]


def recognize():
    h,height=game_window()
    if path_for(pid_for(h))!=TARGET:
        raise ValueError("游戏窗口已改变，请再试一次。")
    proc=subprocess.run([str(HERE/"Dialogue.exe"),str(h),str(height)],
                        capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=7)
    if proc.returncode:
        raise ValueError("无法读取游戏窗口。请等画面稳定后再按 Alt + F8。")
    out=proc.stdout.decode("utf8").strip()
    problems={"BLANK":"游戏渲染画面是空白的。请还原窗口并等画面出现。",
              "NO_ENGINE":"Windows 缺少日语 OCR 组件。",
              "NO_TEXT":"对白区没有读到文字。请按 J 切换日文，等台词显示完整后重试。"}
    if out in problems:
        raise ValueError(problems[out])
    lines=[]
    for line in out.splitlines():
        value,*parts=line.split("\t")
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
    return lines


def capture():
    try:
        events.put(("result",recognize()))
    except Exception as exc:
        events.put(("error",str(exc)[:140]))
    finally:
        busy.clear()


def request_capture():
    if busy.is_set():
        return
    busy.set()
    events.put(("status","正在本机识别日文…"))
    threading.Thread(target=capture,daemon=True).start()


def hotkey():
    active=[]
    for key,mods in [(31,0x4001),(32,0x4003)]:
        if u.RegisterHotKey(None,key,mods,0x77):
            active.append(key)
    if 31 not in active:
        events.put(("error","Alt + F8 已被占用，请点击「识别当前台词」。"))
    if not active:
        return
    msg=w.MSG()
    try:
        while u.GetMessageW(c.byref(msg),None,0,0)>0:
            if msg.message==0x0312:
                request_capture()
    finally:
        for key in active:
            u.UnregisterHotKey(None,key)


def lookup(word):
    word=word.strip()
    if not word:return
    entry.delete(0,"end")
    entry.insert(0,word)
    item=lexicon.get(word)
    if item:
        result.config(text=word+"   〔"+item[0]+"〕\n"+item[1])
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
    if not any("ぁ" <= ch <= "ヿ" for line in lines for ch in line["text"]):
        status.config(text="未检测到假名。如果是中文，请回到游戏按 J 后重新识别。")
    result.config(text="仅点击「有道日汉」时向有道发送输入框中的词。")


def pump():
    while not events.empty():
        kind,data=events.get()
        if kind=="result":
            show_lines(data)
        else:
            status.config(text=data)
            if kind=="error":result.config(text="未更新，保留上次识别结果。")
        if kind in ("result","error"):
            root.deiconify()
            root.lift()
            root.attributes("-topmost",True)
            root.after(1800,lambda:root.attributes("-topmost",False))
    root.after(250,pump)


def button(parent,title,fn):
    return tk.Button(parent,text=title,command=fn,bg=PANEL,fg=FG,activebackground="#53507c",
                     activeforeground=FG,relief="flat",font=("Microsoft YaHei UI",10),cursor="hand2",padx=7,pady=5)


def selected(event):
    if text.tag_ranges("sel"):
        lookup(text.get("sel.first","sel.last"))


def main():
    global root,status,entry,text,result,tokens
    u.SetThreadDpiAwarenessContext(-4)
    root=tk.Tk()
    root.title("日语查词 · 千恋万花")
    root.iconbitmap(str(HERE/"icon_custom_q.ico"))
    root.config(bg=BG,padx=20,pady=16)
    root.minsize(490,540)
    def label(title,size=10,color=FG):
        widget=tk.Label(root,text=title,bg=BG,fg=color,anchor="w",justify="left",wraplength=515,font=("Microsoft YaHei UI",size))
        widget.pack(fill="x",pady=4)
        return widget
    label("千恋＊万花   /   日语查词",15,ROSE)
    label("① 游戏里按 J 看日文，按 C 看中文。",11)
    label("② 日文显示完整后按 Alt + F8，或点下方按钮。",11)
    label("③ 鼠标停在下方词块上，查看读音和中文释义。",11)
    go=button(root,"识别当前台词     Alt + F8",request_capture)
    go.config(bg="#844472",font=("Microsoft YaHei UI",11,"bold"))
    go.pack(fill="x",pady=6)
    status=label("",10,DIM)
    text=tk.Text(root,height=3,width=38,bg=PANEL,fg=FG,insertbackground=FG,
                 font=("Meiryo",12),wrap="char",relief="flat",padx=10,pady=9)
    text.pack(fill="both",expand=True,pady=6)
    text.bind("<ButtonRelease-1>",selected)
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
    label("截图只在本机内存处理。关闭本窗口即停止识别快捷键。",9,DIM)
    status.config(text="等待识别 · 请先让游戏显示日文对白")
    result.config(text="可手动输入日语。仅点「有道日汉」时联网查询该词。")
    threading.Thread(target=hotkey,daemon=True).start()
    pump()
    root.mainloop()


if __name__=="__main__":
    main()
