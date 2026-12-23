import os
import re
import base64
import requests
import time
import concurrent.futures
import subprocess
from urllib.parse import quote

# ===============================
# 配置区
# 凭证：优先从环境变量读取（GitHub Actions 里配 Secrets），不要在代码里写死
FOFA_EMAIL = os.getenv("FOFA_EMAIL", "").strip()
FOFA_KEY = os.getenv("FOFA_KEY", "").strip()
FOFA_COOKIE = os.getenv("FOFA_COOKIE", "").strip()

# 多条查询语句，覆盖面比单一语句大
# 说明：免费账号网页模式每页最多返回 10 条且无法翻页，靠「多组查询」来累积结果
FOFA_QUERIES = [
    'server="udpxy"',
    'server="udpxy" && country="CN"',
    '"udpxy" && country="CN"',
    '"udpxy" && country="HK"',
    '"udpxy" && country="TW"',
    'server="udpxy" && port="5140"',
    '"udpxy" && port="4022"',
]

API_PAGE_SIZE = 1000      # FOFA API 每页条数
API_MAX_PAGES = 5         # 每条查询最多翻几页
WEB_MAX_PAGES = 1         # 网页模式分页无效，固定取第 1 页

# ---- 测速探活参数（卡顿主要由死链/低带宽源导致，这里决定入榜门槛）----
PROBE_SECONDS = 4         # 每条源最多测多少秒
MIN_PROBE_BYTES = 400 * 1024   # 测速期间至少要拉到多少字节才算「真的在出流」
MIN_BITRATE_KBPS = 1200   # 折算带宽低于此值不写进订阅（标清约 1.2Mbps，高清 4Mbps+）
MAX_SOURCES_PER_CHANNEL = 5    # 每个频道保留几个源（供播放器自动换源）

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://fofa.info/",
}

COUNTER_FILE = "计数.txt"
STATUS_FILE = "抓取状态.txt"
IP_DIR = "ip"
RTP_DIR = "rtp"
ZUBO_FILE = "zubo.txt"
IPTV_FILE = "IPTV.txt"

# ===============================
# 分类与映射配置
CHANNEL_CATEGORIES = {
    "央视频道": [
        "CCTV1", "CCTV2", "CCTV3", "CCTV4", "CCTV4欧洲", "CCTV4美洲", "CCTV5", "CCTV5+", "CCTV6", "CCTV7",
        "CCTV8", "CCTV9", "CCTV10", "CCTV11", "CCTV12", "CCTV13", "CCTV14", "CCTV15", "CCTV16", "CCTV17", "CCTV4K", "CCTV8K",
        "兵器科技", "风云音乐", "风云足球", "风云剧场", "怀旧剧场", "第一剧场", "女性时尚", "世界地理", "央视台球", "高尔夫网球",
        "央视文化精品", "卫生健康", "电视指南"
    ],
    "卫视频道": [
        "湖南卫视", "浙江卫视", "江苏卫视", "东方卫视", "深圳卫视", "北京卫视", "广东卫视", "广西卫视", "东南卫视", "海南卫视",
        "河北卫视", "河南卫视", "湖北卫视", "江西卫视", "四川卫视", "重庆卫视", "贵州卫视", "云南卫视", "天津卫视", "安徽卫视",
        "山东卫视", "辽宁卫视", "黑龙江卫视", "吉林卫视", "内蒙古卫视", "宁夏卫视", "山西卫视", "陕西卫视", "甘肃卫视", "青海卫视",
        "新疆卫视", "西藏卫视", "三沙卫视", "兵团卫视", "延边卫视", "安多卫视", "康巴卫视", "农林卫视", "山东教育卫视",
        "中国教育1台", "中国教育2台", "中国教育3台", "中国教育4台", "早期教育"
    ],
    "数字频道": [
        "CHC动作电影", "CHC家庭影院", "CHC影迷电影", "淘电影", "淘精彩", "淘剧场", "淘4K", "淘娱乐", "淘BABY", "淘萌宠", "重温经典",
        "星空卫视", "CHANNEL[V]", "凤凰卫视中文台", "凤凰卫视资讯台", "凤凰卫视香港台", "凤凰卫视电影台", "求索纪录", "求索科学",
        "求索生活", "求索动物", "纪实人文", "金鹰纪实", "纪实科教", "睛彩青少", "睛彩竞技", "睛彩篮球", "睛彩广场舞", "魅力足球", "五星体育",
        "劲爆体育", "快乐垂钓", "茶频道", "先锋乒羽", "天元围棋", "汽摩", "梨园频道", "文物宝库", "武术世界", "哒啵赛事", "哒啵电竞", "黑莓电影", "黑莓动画", 
        "乐游", "生活时尚", "都市剧场", "欢笑剧场", "游戏风云", "金色学堂", "动漫秀场", "新动漫", "卡酷少儿", "金鹰卡通", "优漫卡通", "哈哈炫动", "嘉佳卡通", 
        "中国交通", "中国天气", "华数4K", "华数星影", "华数动作影院", "华数喜剧影院", "华数家庭影院", "华数经典电影", "华数热播剧场", "华数碟战剧场",
        "华数军旅剧场", "华数城市剧场", "华数武侠剧场", "华数古装剧场", "华数魅力时尚", "华数少儿动画", "华数动画", "iHOT爱喜剧", "iHOT爱科幻", 
        "iHOT爱院线", "iHOT爱悬疑", "iHOT爱历史", "iHOT爱谍战", "iHOT爱旅行", "iHOT爱幼教", "iHOT爱玩具", "iHOT爱体育", "iHOT爱赛车", "iHOT爱浪漫", 
        "iHOT爱奇谈", "iHOT爱科学", "iHOT爱动漫",
    ]
}

# ===== 映射（别名 -> 标准名） =====
CHANNEL_MAPPING = {
    "CCTV1": ["CCTV-1", "CCTV-1 HD", "CCTV1 HD", "CCTV-1综合"],
    "CCTV2": ["CCTV-2", "CCTV-2 HD", "CCTV2 HD", "CCTV-2财经"],
    "CCTV3": ["CCTV-3", "CCTV-3 HD", "CCTV3 HD", "CCTV-3综艺"],
    "CCTV4": ["CCTV-4", "CCTV-4 HD", "CCTV4 HD", "CCTV-4中文国际"],
    "CCTV4欧洲": ["CCTV-4欧洲", "CCTV-4欧洲", "CCTV4欧洲 HD", "CCTV-4 欧洲", "CCTV-4中文国际欧洲", "CCTV4中文欧洲"],
    "CCTV4美洲": ["CCTV-4美洲", "CCTV-4北美", "CCTV4美洲 HD", "CCTV-4 美洲", "CCTV-4中文国际美洲", "CCTV4中文美洲"],
    "CCTV5": ["CCTV-5", "CCTV-5 HD", "CCTV5 HD", "CCTV-5体育"],
    "CCTV5+": ["CCTV-5+", "CCTV-5+ HD", "CCTV5+ HD", "CCTV-5+体育赛事"],
    "CCTV6": ["CCTV-6", "CCTV-6 HD", "CCTV6 HD", "CCTV-6电影"],
    "CCTV7": ["CCTV-7", "CCTV-7 HD", "CCTV7 HD", "CCTV-7国防军事"],
    "CCTV8": ["CCTV-8", "CCTV-8 HD", "CCTV8 HD", "CCTV-8电视剧"],
    "CCTV9": ["CCTV-9", "CCTV-9 HD", "CCTV9 HD", "CCTV-9纪录"],
    "CCTV10": ["CCTV-10", "CCTV-10 HD", "CCTV10 HD", "CCTV-10科教"],
    "CCTV11": ["CCTV-11", "CCTV-11 HD", "CCTV11 HD", "CCTV-11戏曲"],
    "CCTV12": ["CCTV-12", "CCTV-12 HD", "CCTV12 HD", "CCTV-12社会与法"],
    "CCTV13": ["CCTV-13", "CCTV-13 HD", "CCTV13 HD", "CCTV-13新闻"],
    "CCTV14": ["CCTV-14", "CCTV-14 HD", "CCTV14 HD", "CCTV-14少儿"],
    "CCTV15": ["CCTV-15", "CCTV-15 HD", "CCTV15 HD", "CCTV-15音乐"],
    "CCTV16": ["CCTV-16", "CCTV-16 HD", "CCTV-16 4K", "CCTV-16奥林匹克", "CCTV16 4K", "CCTV-16奥林匹克4K"],
    "CCTV17": ["CCTV-17", "CCTV-17 HD", "CCTV17 HD", "CCTV-17农业农村"],
    "CCTV4K": ["CCTV4K超高清", "CCTV-4K超高清", "CCTV-4K 超高清", "CCTV 4K"],
    "CCTV8K": ["CCTV8K超高清", "CCTV-8K超高清", "CCTV-8K 超高清", "CCTV 8K"],
    "兵器科技": ["CCTV-兵器科技", "CCTV兵器科技"],
    "风云音乐": ["CCTV-风云音乐", "CCTV风云音乐"],
    "第一剧场": ["CCTV-第一剧场", "CCTV第一剧场"],
    "风云足球": ["CCTV-风云足球", "CCTV风云足球"],
    "风云剧场": ["CCTV-风云剧场", "CCTV风云剧场"],
    "怀旧剧场": ["CCTV-怀旧剧场", "CCTV怀旧剧场"],
    "女性时尚": ["CCTV-女性时尚", "CCTV女性时尚"],
    "世界地理": ["CCTV-世界地理", "CCTV世界地理"],
    "央视台球": ["CCTV-央视台球", "CCTV央视台球"],
    "高尔夫网球": ["CCTV-高尔夫网球", "CCTV高尔夫网球", "CCTV央视高网", "CCTV-高尔夫·网球", "央视高网"],
    "央视文化精品": ["CCTV-央视文化精品", "CCTV央视文化精品", "CCTV文化精品", "CCTV-文化精品", "文化精品"],
    "卫生健康": ["CCTV-卫生健康", "CCTV卫生健康"],
    "电视指南": ["CCTV-电视指南", "CCTV电视指南"],
    "农林卫视": ["陕西农林卫视"],
    "三沙卫视": ["海南三沙卫视"],
    "兵团卫视": ["新疆兵团卫视"],
    "延边卫视": ["吉林延边卫视"],
    "安多卫视": ["青海安多卫视"],
    "康巴卫视": ["四川康巴卫视"],
    "山东教育卫视": ["山东教育", "山东教育卫视 576"],
    "中国教育1台": ["CETV1", "中国教育一台", "中国教育1", "CETV-1 综合教育", "CETV-1"],
    "中国教育2台": ["CETV2", "中国教育二台", "中国教育2", "CETV-2 空中课堂", "CETV-2"],
    "中国教育3台": ["CETV3", "中国教育三台", "中国教育3", "CETV-3 教育服务", "CETV-3"],
    "中国教育4台": ["CETV4", "中国教育四台", "中国教育4", "CETV-4 职业教育", "CETV-4"],
    "早期教育": ["中国教育5台", "中国教育5", "中国教育五台", "CETV早期教育", "华电早期教育", "CETV 早期教育", "CETV-5", "CETV5"],
    "湖南卫视": ["湖南卫视4K"],
    "北京卫视": ["北京卫视4K"],
    "东方卫视": ["东方卫视4K"],
    "广东卫视": ["广东卫视4K"],
    "深圳卫视": ["深圳卫视4K"],
    "山东卫视": ["山东卫视4K"],
    "四川卫视": ["四川卫视4K"],
    "浙江卫视": ["浙江卫视4K"],
    "CHC影迷电影": ["CHC高清电影", "CHC-影迷电影", "影迷电影", "chc高清电影"],
    "淘电影": ["IPTV淘电影", "北京IPTV淘电影", "北京淘电影"],
    "淘精彩": ["IPTV淘精彩", "北京IPTV淘精彩", "北京淘精彩"],
    "淘剧场": ["IPTV淘剧场", "北京IPTV淘剧场", "北京淘剧场"],
    "淘4K": ["IPTV淘4K", "北京IPTV4K超清", "北京淘4K", "淘4K", "淘 4K"],
    "淘娱乐": ["IPTV淘娱乐", "北京IPTV淘娱乐", "北京淘娱乐"],
    "淘BABY": ["IPTV淘BABY", "北京IPTV淘BABY", "北京淘BABY", "IPTV淘baby", "北京IPTV淘baby", "北京淘baby"],
    "淘萌宠": ["IPTV淘萌宠", "北京IPTV萌宠TV", "北京淘萌宠"],
    "魅力足球": ["上海魅力足球"],
    "睛彩青少": ["睛彩羽毛球"],
    "求索纪录": ["求索记录", "求索纪录4K", "求索记录4K", "求索纪录 4K", "求索记录 4K"],
    "金鹰纪实": ["湖南金鹰纪实", "金鹰记实"],
    "纪实科教": ["北京纪实科教", "BRTV纪实科教", "纪实科教8K"],
    "星空卫视": ["星空衛視", "星空衛视", "星空卫視"],
    "CHANNEL[V]": ["CHANNEL-V", "Channel[V]"],
    "凤凰卫视中文台": ["凤凰中文", "凤凰中文台", "凤凰卫视中文", "凤凰卫视"],
    "凤凰卫视香港台": ["凤凰香港台", "凤凰卫视香港", "凤凰香港"],
    "凤凰卫视资讯台": ["凤凰资讯", "凤凰资讯台", "凤凰咨询", "凤凰咨询台", "凤凰卫视咨询台", "凤凰卫视资讯", "凤凰卫视咨询"],
    "凤凰卫视电影台": ["凤凰电影", "凤凰电影台", "凤凰卫视电影", "鳳凰衛視電影台", " 凤凰电影"],
    "茶频道": ["湖南茶频道"],
    "快乐垂钓": ["湖南快乐垂钓"],
    "先锋乒羽": ["湖南先锋乒羽"],
    "天元围棋": ["天元围棋频道"],
    "汽摩": ["重庆汽摩", "汽摩频道", "重庆汽摩频道"],
    "梨园频道": ["河南梨园频道", "梨园", "河南梨园"],
    "文物宝库": ["河南文物宝库"],
    "武术世界": ["河南武术世界"],
    "乐游": ["乐游频道", "上海乐游频道", "乐游纪实", "SiTV乐游频道", "SiTV 乐游频道"],
    "欢笑剧场": ["上海欢笑剧场4K", "欢笑剧场 4K", "欢笑剧场4K", "上海欢笑剧场"],
    "生活时尚": ["生活时尚4K", "SiTV生活时尚", "上海生活时尚"],
    "都市剧场": ["都市剧场4K", "SiTV都市剧场", "上海都市剧场"],
    "游戏风云": ["游戏风云4K", "SiTV游戏风云", "上海游戏风云"],
    "金色学堂": ["金色学堂4K", "SiTV金色学堂", "上海金色学堂"],
    "动漫秀场": ["动漫秀场4K", "SiTV动漫秀场", "上海动漫秀场"],
    "卡酷少儿": ["北京KAKU少儿", "BRTV卡酷少儿", "北京卡酷少儿", "卡酷动画"],
    "哈哈炫动": ["炫动卡通", "上海哈哈炫动"],
    "优漫卡通": ["江苏优漫卡通", "优漫漫画"],
    "金鹰卡通": ["湖南金鹰卡通"],
    "中国交通": ["中国交通频道"],
    "中国天气": ["中国天气频道"],
    "华数4K": ["华数低于4K", "华数4K电影", "华数爱上4K"],
    "iHOT爱喜剧": ["iHOT 爱喜剧", "IHOT 爱喜剧", "IHOT爱喜剧", "ihot爱喜剧", "爱喜剧", "ihot 爱喜剧"],
    "iHOT爱科幻": ["iHOT 爱科幻", "IHOT 爱科幻", "IHOT爱科幻", "ihot爱科幻", "爱科幻", "ihot 爱科幻"],
    "iHOT爱院线": ["iHOT 爱院线", "IHOT 爱院线", "IHOT爱院线", "ihot爱院线", "ihot 爱院线", "爱院线"],
    "iHOT爱悬疑": ["iHOT 爱悬疑", "IHOT 爱悬疑", "IHOT爱悬疑", "ihot爱悬疑", "ihot 爱悬疑", "爱悬疑"],
    "iHOT爱历史": ["iHOT 爱历史", "IHOT 爱历史", "IHOT爱历史", "ihot爱历史", "ihot 爱历史", "爱历史"],
    "iHOT爱谍战": ["iHOT 爱谍战", "IHOT 爱谍战", "IHOT爱谍战", "ihot爱谍战", "ihot 爱谍战", "爱谍战"],
    "iHOT爱旅行": ["iHOT 爱旅行", "IHOT 爱旅行", "IHOT爱旅行", "ihot爱旅行", "ihot 爱旅行", "爱旅行"],
    "iHOT爱幼教": ["iHOT 爱幼教", "IHOT 爱幼教", "IHOT爱幼教", "ihot爱幼教", "ihot 爱幼教", "爱幼教"],
    "iHOT爱玩具": ["iHOT 爱玩具", "IHOT 爱玩具", "IHOT爱玩具", "ihot爱玩具", "ihot 爱玩具", "爱玩具"],
    "iHOT爱体育": ["iHOT 爱体育", "IHOT 爱体育", "IHOT爱体育", "ihot爱体育", "ihot 爱体育", "爱体育"],
    "iHOT爱赛车": ["iHOT 爱赛车", "IHOT 爱赛车", "IHOT爱赛车", "ihot爱赛车", "ihot 爱赛车", "爱赛车"],
    "iHOT爱浪漫": ["iHOT 爱浪漫", "IHOT 爱浪漫", "IHOT爱浪漫", "ihot爱浪漫", "ihot 爱浪漫", "爱浪漫"],
    "iHOT爱奇谈": ["iHOT 爱奇谈", "IHOT 爱奇谈", "IHOT爱奇谈", "ihot爱奇谈", "ihot 爱奇谈", "爱奇谈"],
    "iHOT爱科学": ["iHOT 爱科学", "IHOT 爱科学", "IHOT爱科学", "ihot爱科学", "ihot 爱科学", "爱科学"],
    "iHOT爱动漫": ["iHOT 爱动漫", "IHOT 爱动漫", "IHOT爱动漫", "ihot爱动漫", "ihot 爱动漫", "爱动漫"],
}

# ===============================
# 计数逻辑
def get_run_count():
    if os.path.exists(COUNTER_FILE):
        try:
            return int(open(COUNTER_FILE).read().strip())
        except:
            return 0
    return 0

def save_run_count(count):
    open(COUNTER_FILE, "w").write(str(count))

def check_and_clear_files_by_run_count():
    os.makedirs(IP_DIR, exist_ok=True)
    count = get_run_count() + 1
    if count >= 73:
        print(f"🧹 第 {count} 次运行，清空 {IP_DIR} 下所有 .txt 文件")
        for f in os.listdir(IP_DIR):
            if f.endswith(".txt"):
                os.remove(os.path.join(IP_DIR, f))
        save_run_count(1)
        return "w", 1
    else:
        save_run_count(count)
        return "a", count

# ===============================
# IP 运营商判断：优先用 ip-api 返回的 isp 字段，失败再退回网段前缀
ISP_KEYWORDS = [
    ("电信", ["电信", "chinanet", "ctc", "chinatelecom", "telecom"]),
    ("联通", ["联通", "unicom", "china169", "cucc"]),
    ("移动", ["移动", "cmcc", "chinamobile", "cmi"]),
]


def isp_from_name(isp_name):
    if not isp_name:
        return "未知"
    low = isp_name.lower()
    for label, keys in ISP_KEYWORDS:
        for k in keys:
            if k in low:
                return label
    return "未知"


def get_isp(ip, isp_name=""):
    isp = isp_from_name(isp_name)
    if isp != "未知":
        return isp
    # 兜底：按常见网段前缀粗判
    if re.match(r"^(1\.|14\.|27\.|36\.|39\.|42\.|49\.|58\.|59\.|60\.|61\.|101\.|106\.|110\.|111\.|112\.|113\.|114\.|115\.|116\.|117\.|118\.|119\.|120\.|121\.|122\.|123\.|124\.|125\.|171\.|175\.|180\.|182\.|183\.|202\.|203\.|210\.|211\.|218\.|219\.|220\.|221\.|222\.)", ip):
        return "电信"
    if re.match(r"^(43\.|45\.|58\.|60\.|61\.|110\.|111\.|112\.|113\.|116\.|117\.|119\.|120\.|121\.|122\.|123\.|124\.|150\.|153\.|154\.|156\.|175\.|180\.|182\.|183\.|184\.|186\.|202\.|203\.|211\.|218\.|219\.|220\.|221\.|222\.)", ip):
        return "联通"
    if re.match(r"^(36\.|37\.|38\.|39\.|100\.|101\.|102\.|103\.|104\.|105\.|106\.|107\.|108\.|109\.|111\.|112\.|117\.|118\.|120\.|183\.|223\.)", ip):
        return "移动"
    return "未知"


# ===============================
# geo/ISP 查询：使用 ip-api 批量接口（一次 100 个 IP），比逐个查快且不容易被限流
def batch_lookup_geo(ips, chunk_size=100):
    result = {}
    ip_list = list(ips)
    for i in range(0, len(ip_list), chunk_size):
        chunk = ip_list[i:i + chunk_size]
        payload = [{"query": ip, "lang": "zh-CN"} for ip in chunk]
        try:
            r = requests.post("http://ip-api.com/batch", json=payload, timeout=20)
            data = r.json()
            # ip-api 成功时返回 list；失败时返回 dict 带 message
            if isinstance(data, list):
                for ip, item in zip(chunk, data):
                    if isinstance(item, dict) and item.get("status") == "success":
                        result[ip] = (
                            item.get("regionName") or "未知",
                            item.get("isp") or "",
                        )
            else:
                print(f"⚠️ 批量查询返回异常：{data}")
        except Exception as e:
            print(f"⚠️ 批量查询失败（{len(chunk)} 个 IP）：{e}")
        time.sleep(2)
    return result


# ===============================
# FOFA 抓取：优先用 API，拿不到就用网页模式兜底
def qbase64(query):
    return base64.b64encode(query.encode("utf-8")).decode("ascii")


def normalize_host(raw):
    if not raw:
        return None
    h = raw.strip()
    for prefix in ("https://", "http://"):
        if h.startswith(prefix):
            h = h[len(prefix):]
    h = h.split("/")[0].split("?")[0].strip()
    if not h or ":" not in h:
        return None
    ip, _, port = h.rpartition(":")
    if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", ip):
        return None
    if not port.isdigit() or not (1 <= int(port) <= 65535):
        return None
    return f"{ip}:{port}"


def fetch_by_api(query):
    hosts = set()
    failed = False
    for page in range(1, API_MAX_PAGES + 1):
        params = {
            "email": FOFA_EMAIL,
            "key": FOFA_KEY,
            "qbase64": qbase64(query),
            "page": page,
            "size": API_PAGE_SIZE,
            "fields": "host,ip,port",
        }
        try:
            r = requests.get("https://fofa.info/api/v1/search/all", params=params,
                             headers=HEADERS, timeout=25)
            data = r.json()
        except Exception as e:
            print(f"❌ API 请求失败：{e}")
            failed = True
            break
        if data.get("error"):
            print(f"❌ API 返回错误：{data.get('errmsg')}")
            failed = True
            break
        rows = data.get("results") or []
        for row in rows:
            host = row[0] if isinstance(row, list) and row else row
            h = normalize_host(host)
            if h:
                hosts.add(h)
        print(f"   API 第 {page} 页：{len(rows)} 条，累计去重 {len(hosts)} 个")
        if len(rows) < API_PAGE_SIZE:
            break
        time.sleep(2)
    return hosts, failed


def fetch_by_web(query):
    hosts = set()
    cookies = {}
    if FOFA_COOKIE:
        for part in FOFA_COOKIE.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                cookies[k.strip()] = v.strip()
    for page in range(1, WEB_MAX_PAGES + 1):
        url = f"https://fofa.info/result?qbase64={quote(qbase64(query))}&page={page}"
        try:
            r = requests.get(url, headers=HEADERS, cookies=cookies or None, timeout=25)
        except Exception as e:
            print(f"❌ 网页请求失败：{e}")
            break
        text = r.text
        found = set()
        # 覆盖几种可能的结果形态
        for pat in (r'<a[^>]+href="https?://([\d\.]+:\d+)"',
                    r'"host"\s*:\s*"([\d\.]+:\d+)"',
                    r'https?://([\d\.]+:\d+)/'):
            for m in re.findall(pat, text):
                h = normalize_host(m)
                if h:
                    found.add(h)
        hosts |= found
        print(f"   网页第 {page} 页：解析到 {len(found)} 个，累计 {len(hosts)} 个")
        if not found:
            if page == 1:
                print("   提示：页面未解析到结果，通常是 FOFA 未登录/被风控。")
            break
        time.sleep(3)
    return hosts


def collect_hosts():
    mode = "api" if (FOFA_EMAIL and FOFA_KEY) else "web"
    print(f"🔧 抓取模式：{mode}（API 模式需要 FOFA_EMAIL / FOFA_KEY）")
    all_hosts = set()
    per_query = {}
    for q in FOFA_QUERIES:
        print(f"📡 查询：{q}")
        got = set()
        if mode == "api":
            got, failed = fetch_by_api(q)
            if failed:
                print("↩️ API 不可用（额度不足或凭证失效），本轮自动回退到网页模式")
                mode = "web(fallback)"
                got = fetch_by_web(q)
        else:
            got = fetch_by_web(q)
        per_query[q] = len(got)
        all_hosts |= got
        time.sleep(2)
    return all_hosts, per_query, mode


def write_status(mode, per_query, total_hosts, written, run_count):
    lines = [
        f"运行时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"抓取模式：{mode}",
        f"查询数量：{len(FOFA_QUERIES)}",
    ]
    for q, n in per_query.items():
        lines.append(f"  {q} -> {n} 个")
    lines.append(f"抓取结果总计（去重后）：{total_hosts} 个")
    lines.append(f"写入 ip 文件：{written} 个")
    lines.append(f"当前轮次：{run_count}")
    if total_hosts == 0:
        lines.append("")
        lines.append("⚠️ 本轮没有抓到任何数据。常见原因：")
        lines.append("1) 未配置 FOFA_EMAIL / FOFA_KEY（API 模式需要，仓库 Settings → Secrets 里添加）")
        lines.append("2) 网页模式未带登录 Cookie（可添加 FOFA_COOKIE Secret）")
        lines.append("3) FOFA 请求被限流或页面结构变化")
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


# ===============================
# 第一阶段：抓取 + 分类写入
def first_stage():
    all_hosts, per_query, mode = collect_hosts()

    geo = batch_lookup_geo({h.split(":")[0] for h in all_hosts})

    province_isp_dict = {}
    for ip_port in all_hosts:
        ip = ip_port.split(":")[0]
        province, isp_name = geo.get(ip, ("未知", ""))
        isp = get_isp(ip, isp_name)
        if isp == "未知":
            continue
        fname = f"{province}{isp}.txt"
        province_isp_dict.setdefault(fname, set()).add(ip_port)

    mode_w, run_count = check_and_clear_files_by_run_count()
    written = 0
    for filename, ip_set in province_isp_dict.items():
        path = os.path.join(IP_DIR, filename)
        with open(path, mode_w, encoding="utf-8") as f:
            for ip_port in sorted(ip_set):
                f.write(ip_port + "\n")
        written += len(ip_set)
        print(f"{path} 已{'覆盖' if mode_w == 'w' else '追加'}写入 {len(ip_set)} 个 IP")

    write_status(mode, per_query, len(all_hosts), written, run_count)
    print(f"✅ 第一阶段完成，当前轮次：{run_count}")
    return run_count

# ===============================
# 第二阶段：生成 zubo.txt
def second_stage():
    print("🔔 第二阶段触发：生成 zubo.txt")
    combined_lines = []
    for ip_file in os.listdir(IP_DIR):
        if not ip_file.endswith(".txt"):
            continue
        ip_path = os.path.join(IP_DIR, ip_file)
        rtp_path = os.path.join(RTP_DIR, ip_file)
        if not os.path.exists(rtp_path):
            continue

        with open(ip_path, encoding="utf-8") as f1, open(rtp_path, encoding="utf-8") as f2:
            ip_lines = [x.strip() for x in f1 if x.strip()]
            rtp_lines = [x.strip() for x in f2 if x.strip()]

        if not ip_lines or not rtp_lines:
            continue

        for ip_port in ip_lines:
            for rtp_line in rtp_lines:
                if "," not in rtp_line:
                    continue
                ch_name, rtp_url = rtp_line.split(",", 1)
                combined_lines.append(f"{ch_name},http://{ip_port}/rtp/{rtp_url.split('rtp://')[1]}")

    # 去重
    unique = {}
    for line in combined_lines:
        url_part = line.split(",", 1)[1]
        if url_part not in unique:
            unique[url_part] = line

    if not unique and os.path.exists(ZUBO_FILE):
        old = open(ZUBO_FILE, encoding="utf-8").read().strip()
        if old:
            print("⚠️ 本轮无新增 URL，保留原 zubo.txt 不覆盖")
            return

    with open(ZUBO_FILE, "w", encoding="utf-8") as f:
        for line in unique.values():
            f.write(line + "\n")
    print(f"🎯 第二阶段完成，共 {len(unique)} 条有效 URL")

# ===============================
# ===============================
# ===============================
# 第三阶段：检测代表频道并生成 IPTV.txt（使用 ffprobe + 映射匹配 + 分类排序）
def third_stage():
    print("🧩 第三阶段：测速探活并生成 IPTV.txt")
    if not os.path.exists(ZUBO_FILE):
        print("⚠️ zubo.txt 不存在，跳过")
        return

    def measure_stream(url, max_bytes=MIN_PROBE_BYTES, max_sec=PROBE_SECONDS):
        """真实拉流测速：返回估算码率 kbps，0 表示不可用。
        只看 HTTP 200 会把大量『连上就断』的源放进订阅，从而卡顿。"""
        got = 0
        try:
            r = requests.get(url, stream=True, timeout=(4, max_sec + 3),
                             headers={"User-Agent": "Lavf/59.27.100"})
            if r.status_code not in (200, 206):
                r.close()
                return 0.0
            start = time.time()
            for chunk in r.iter_content(65536):
                got += len(chunk)
                if got >= max_bytes or time.time() - start > max_sec:
                    break
            r.close()
            el = max(time.time() - start, 0.1)
            if got < max_bytes * 0.6:      # 数据量不够，视为不稳/带宽不足
                return 0.0
            return got * 8 / 1000 / min(el, max_sec)
        except Exception:
            # 拉流失败时再给 ffprobe 一次机会（少数代理对 Range/长连接挑剔）
            try:
                result = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                     "-read_intervals", "%+2", "-i", url],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    timeout=max_sec + 4)
                return MIN_BITRATE_KBPS if b"codec_type" in result.stdout else 0.0
            except Exception:
                return 0.0

    # 建立别名映射反查表
    alias_map = {}
    for main_name, aliases in CHANNEL_MAPPING.items():
        for alias in aliases:
            alias_map[alias] = main_name

    # 按代理 IP 分组（同一 udpxy 往往承载整套频道）
    groups = {}
    with open(ZUBO_FILE, encoding="utf-8") as f:
        for line in f:
            if "," not in line:
                continue
            ch_name, url = line.strip().split(",", 1)
            ch_main = alias_map.get(ch_name, ch_name)
            m = re.match(r"http://(.*?)/", url)
            if m:
                groups.setdefault(m.group(1), []).append((ch_main, url))

    print(f"ℹ️ 候选代理 {len(groups)} 个，开始测速（阈值 {MIN_BITRATE_KBPS} kbps）")

    # 组级测速：组内多点抽样，取该组最快值作为整组带宽
    def probe_group(item):
        ip, entries = item
        cands = [u for c, u in entries if c == "CCTV1"][:2]
        others = [u for c, u in entries if c != "CCTV1"]
        if others:
            step = max(1, len(others) // 4)
            cands += others[::step][:4]
        best = 0.0
        for u in cands:
            best = max(best, measure_stream(u))
            if best >= MIN_BITRATE_KBPS:
                break
        if best < MIN_BITRATE_KBPS:
            return ip, 0.0, []
        return ip, best, entries

    scored = []           # (kbps, ip, channel, url)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        for ip, kbps, entries in pool.map(probe_group, groups.items()):
            if kbps <= 0:
                continue
            for c, u in entries:
                scored.append((kbps, ip, c, u))

    category_names = set()
    for ch_list in CHANNEL_CATEGORIES.values():
        category_names |= set(ch_list)

    usable = [x for x in scored if x[2] in category_names]
    print(f"ℹ️ 测速通过 {len(scored)} 条，其中可归类 {len(usable)} 条，"
          f"涉及代理 {len({x[1] for x in scored})} 个")

    # 测速结果太少时（常见：Actions 出口到国内组播代理不通），退化为不过滤输出，
    # 保证订阅永远有内容；这类源能否播由播放器自己判断
    if len(usable) < 3:
        print(f"⚠️ 测速可归类条数仅 {len(usable)} 条，改用「不过滤」模式生成订阅列表")
        scored = []
        for ip, entries in groups.items():
            for c, u in entries:
                scored.append((0.0, ip, c, u))
        usable = [x for x in scored if x[2] in category_names]
        print(f"ℹ️ 不过滤模式可归类候选 {len(usable)} 条 / 总候选 {len(scored)} 条")

    if len(usable) < 3 and os.path.exists(IPTV_FILE):
        old_lines = open(IPTV_FILE, encoding="utf-8").read().splitlines()
        if len(old_lines) > 10:
            print(f"⚠️ 本轮仅得到 {len(usable)} 条，保留原 IPTV.txt（{len(old_lines)} 行）不覆盖")
            return

    # 按带宽降序，保证播放器优先命中快的源
    usable.sort(key=lambda x: -x[0])

    with open(IPTV_FILE, "w", encoding="utf-8") as f:
        for category, ch_list in CHANNEL_CATEGORIES.items():
            f.write(f"{category},#genre#\n")
            for ch in ch_list:
                picked = 0
                for kbps, ip, c, u in usable:
                    if c != ch:
                        continue
                    f.write(f"{c},{u}\n")
                    picked += 1
                    # 同频道保留多个源用于自动换源，但不超过上限
                    if picked >= MAX_SOURCES_PER_CHANNEL:
                        break
            f.write("\n")

    print(f"✅ IPTV.txt 生成完成，共 {len(usable)} 条有效源（每频道最多 {MAX_SOURCES_PER_CHANNEL} 个）")

# ===============================
# 文件推送
def push_all_files():
    print("🚀 推送所有更新文件到 GitHub...")
    os.system('git config --global user.name "github-actions"')
    os.system('git config --global user.email "github-actions@users.noreply.github.com"')
    os.system("git add 计数.txt 抓取状态.txt")
    os.system("git add ip/*.txt || true")
    os.system("git add zubo.txt IPTV.txt || true")
    os.system('git commit -m "自动更新：计数、抓取状态、IP文件、zubo.txt、IPTV.txt" || echo "⚠️ 无需提交"')
    branch = os.getenv("GITHUB_REF_NAME", "main")
    os.system(f'git push origin "HEAD:{branch}" || echo "⚠️ 推送失败"')

# ===============================
# 主执行逻辑
if __name__ == "__main__":
    run_count = first_stage()
    # 每轮都重建 zubo.txt 与 IPTV.txt（内部已有「探不到就保留旧文件」保护，
    # 不会再用空结果覆盖订阅）
    second_stage()
    third_stage()
    push_all_files()
