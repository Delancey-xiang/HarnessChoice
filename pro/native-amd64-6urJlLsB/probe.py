import urllib.request as u,concurrent.futures as c,time,re
sites=['https://ppa.launchpadcontent.net/deadsnakes/ppa/ubuntu/pool/main/p/python3.12/','https://mirrors.aliyun.com/anaconda/pkgs/main/linux-64/','https://mirrors.huaweicloud.com/python/3.12.10/Python-3.12.10.tar.xz','https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone/','https://repo.huaweicloud.com/anaconda/pkgs/main/linux-64/','https://www.python.org/ftp/python/3.12.10/Python-3.12.10.tar.xz','https://mirrors.aliyun.com/ubuntu/pool/main/p/python3.12/','https://mirror.nju.edu.cn/ubuntu/pool/main/p/python3.12/','https://registry-1.docker.io/v2/','https://auth.docker.io/']
def get(s):
 try:
  t=time.time()
  with u.urlopen(s,timeout=10) as r:
   b=r.read(160000)
   print(s,r.status,len(b),round(time.time()-t,2),re.findall(r'href="(python3.12-minimal[^"]*22.04[^"]*amd64.deb)"',b.decode(errors="ignore"))[-2:],flush=True)
 except Exception as e:print(s,str(e)[:90],flush=True)
with c.ThreadPoolExecutor(6) as ex: list(ex.map(get,sites))
