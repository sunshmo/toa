from toa import Toa

toa = Toa()

defaults = ["xml", "eml", "json", "jsonl", "txt", "md"]
urls = [
    "https://example.org/html",
    "ws://localhost:8000/ws",
    "ftp://test.example.net/readme.txt",
]
extras = [
    "rss",
    "msg",
    "xlsx",
    "xls",
    "docx",
    "pdf",
    "epub",
    "pptx",
    "csv",
]
medias = ["wav", "mp3", "mp4", "mov"]

print(Toa.html2md("<p>html2md</p>"))
