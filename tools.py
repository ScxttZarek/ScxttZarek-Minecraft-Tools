"""ScxttZarek Minecraft Tools v0.1.1-beta — Java Edition."""
import argparse
import json
import math
import os
import socket
import struct
import stat
import time
import zlib
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

VERSION = "0.1.1-beta"


def is_special(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0) &
                                             getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400))


def folder(value):
    p = Path(value).expanduser()
    if not p.is_dir() or is_special(p.lstat()):
        raise ValueError("Diretório inválido ou link.")
    return p.resolve()


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def world_snapshot(world):
    contents, skipped = {}, []
    def fail(e): raise e
    for directory, dirs, names in os.walk(world, onerror=fail, followlinks=False):
        allowed = []
        for name in sorted(dirs):
            p = Path(directory)/name
            if is_special(p.lstat()):
                skipped.append(p.relative_to(world).as_posix())
            else: allowed.append(name)
        dirs[:] = allowed
        for name in sorted(names):
            p = Path(directory)/name
            rel=p.relative_to(world).as_posix()
            info=p.lstat()
            if is_special(info) or not stat.S_ISREG(info.st_mode):
                skipped.append(rel)
                continue
            if not safe_zip_name(rel):
                raise ValueError(f"Nome de arquivo inseguro para ZIP: {rel}")
            contents[rel]=fingerprint(info)
    return contents, sorted(skipped)


def backup(world, destination):
    world = folder(world)
    snapshot, skipped = world_snapshot(world)
    if "level.dat" not in snapshot:
        raise ValueError("A pasta precisa conter level.dat regular.")
    dest = Path(destination).expanduser().absolute()
    if dest.suffix.lower() != ".zip" or not dest.parent.is_dir():
        raise ValueError("Informe um ZIP em uma pasta existente.")
    dest = dest.parent.resolve() / dest.name
    if dest.is_relative_to(world) or dest.exists() or dest.is_symlink():
        raise ValueError("Destino deve ser novo e ficar fora do mundo.")
    fd, name = tempfile.mkstemp(prefix=".backup-", suffix=".zip", dir=dest.parent)
    os.close(fd)
    temp = Path(name)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for rel, before in snapshot.items():
                p=world/rel
                info=p.lstat()
                if is_special(info) or fingerprint(info)!=before:
                    raise ValueError(f"Mundo mudou antes da leitura: {rel}. Feche o jogo.")
                z.write(p,rel)
                if fingerprint(p.lstat())!=before:
                    raise ValueError(f"Mundo mudou durante a leitura: {rel}. Feche o jogo.")
        with zipfile.ZipFile(temp) as z:
            if z.testzip() is not None: raise ValueError("CRC inválido no backup.")
            if set(z.namelist()) != set(snapshot): raise ValueError("Arquivos ausentes no backup.")
        if world_snapshot(world)!=(snapshot,skipped):
            raise ValueError("Mundo mudou durante o backup. Feche o jogo e tente novamente.")
        os.link(temp,dest)  # never overwrite an existing ZIP
        return {"archive": str(dest), "files": len(snapshot), "bytes": dest.stat().st_size, "skipped":skipped}
    finally:
        temp.unlink(missing_ok=True)


def nether(x,z,direction):
    if direction not in ("to-nether","to-overworld") or not all(math.isfinite(v) for v in (x,z)):
        raise ValueError("Coordenadas ou direção inválida.")
    factor = 0.125 if direction == "to-nether" else 8
    result = (x*factor,z*factor)
    if not all(math.isfinite(v) for v in result): raise ValueError("Resultado fora do intervalo numérico.")
    return dict(zip(("x","z"),result))


def safe_zip_name(name):
    if not name or any(ord(c)<32 for c in name) or "\\" in name or ":" in name:
        return False
    # Directory entries may have one trailing slash, but not empty, dot or parent segments.
    clean=name[:-1] if name.endswith("/") else name
    return bool(clean) and all(part not in ("",".","..") for part in clean.split("/"))


def zip_names(z):
    entries=z.infolist()
    if len(entries)>100000: raise ValueError("ZIP contém mais de 100.000 entradas.")
    names=[i.filename for i in entries]
    if len(names)!=len(set(names)): raise ValueError("Entradas duplicadas no ZIP.")
    return names


def small_read(z,name):
    info=z.getinfo(name)
    if info.file_size > 1024*1024:
        raise ValueError(f"Metadados acima de 1 MiB: {name}")
    if info.flag_bits & 1:
        raise ValueError(f"Metadados criptografados: {name}")
    return z.read(info)


def format_tuple(value):
    if type(value) is int and value>0: return (value,0)
    if (isinstance(value,list) and len(value)==2 and
        all(type(v) is int and v>=0 for v in value) and value[0]>0):
        return tuple(value)
    return None


def resource_pack(path):
    p = Path(path).expanduser()
    issues=[]
    try:
        if p.is_dir():
            meta=p/"pack.mcmeta"
            if not meta.is_file() or is_special(meta.lstat()) or meta.stat().st_size>1024*1024:
                raise ValueError("pack.mcmeta ausente ou grande demais.")
            data=json.loads(meta.read_bytes())
            assets=(p/"assets").is_dir() and not is_special((p/"assets").lstat())
        else:
            with zipfile.ZipFile(p) as z:
                names=zip_names(z)
                if not all(safe_zip_name(n) for n in names): issues.append("Caminho inseguro no ZIP.")
                data=json.loads(small_read(z,"pack.mcmeta"))
                assets=any(n.startswith("assets/") for n in names)
        pack=data.get("pack",{}) if isinstance(data,dict) else {}
        if not isinstance(pack,dict):
            issues.append("Campo pack inválido.")
            pack={}
        fmt=pack.get("pack_format")
        lower,upper=map(format_tuple,(pack.get("min_format"),pack.get("max_format")))
        if type(fmt) is not int or fmt<1:
            if lower is None or upper is None: issues.append("pack_format positivo ou min_format/max_format válidos necessários.")
        if ("min_format" in pack or "max_format" in pack) and (lower is None or upper is None or lower>upper):
            issues.append("Intervalo min_format/max_format inválido.")
        if not isinstance(pack.get("description"),(str,list,dict)): issues.append("Descrição ausente ou inválida.")
        if not assets: issues.append("Pasta assets ausente.")
    except (KeyError, ValueError, OSError, RuntimeError, EOFError, zlib.error, zipfile.BadZipFile) as e:
        issues.append(str(e))
    return {"valid": not issues, "issues": issues, "scope":"Verificação estrutural, não compatibilidade no jogo."}


def export_mods(path):
    root=folder(path)
    entries=[]
    for p in sorted(root.iterdir()):
        if p.suffix.lower()!=".jar" or not p.is_file() or is_special(p.lstat()): continue
        entry={"file":p.name,"loader":"unknown","mods":[]}
        try:
            with zipfile.ZipFile(p) as z:
                names=set(zip_names(z))
                if "fabric.mod.json" in names:
                    obj=json.loads(small_read(z,"fabric.mod.json"))
                    entry.update(loader="Fabric",mods=[{"id":obj.get("id"),"version":obj.get("version")}])
                elif "quilt.mod.json" in names:
                    obj=json.loads(small_read(z,"quilt.mod.json"))["quilt_loader"]
                    entry.update(loader="Quilt",mods=[{"id":obj.get("id"),"version":obj.get("version")}])
                else:
                    for name,loader in [("META-INF/neoforge.mods.toml","NeoForge"),("META-INF/mods.toml","Forge")]:
                        if name in names:
                            obj=tomllib.loads(small_read(z,name).decode())
                            entry.update(loader=loader,mods=[{"id":m.get("modId"),"version":m.get("version")} for m in obj.get("mods",[])])
                            break
        except (KeyError, AttributeError, TypeError, ValueError, OSError, RuntimeError, EOFError, zlib.error, zipfile.BadZipFile) as e:
            entry["error"]=str(e)
        entries.append(entry)
    return entries


def varint(n):
    n &= 0xffffffff
    out=bytearray()
    while n>127:
        out.append((n&127)|128); n >>= 7
    out.append(n)
    return bytes(out)


def read_varint(stream):
    n=0
    for i in range(5):
        b=stream.read(1)
        if not b: raise EOFError("Conexão encerrada.")
        if i==4 and b[0]&0xf0: raise ValueError("VarInt excede 32 bits.")
        n |= (b[0]&127)<<(i*7)
        if not b[0]&128: return n
    raise ValueError("VarInt inválido.")


def send_packet(sock,body):
    sock.sendall(varint(len(body))+body)


class DeadlineReader:
    def __init__(self,sock,deadline):
        self.sock,self.deadline=sock,deadline

    def read(self,n):
        parts=bytearray()
        while len(parts)<n:
            remaining=self.deadline-time.monotonic()
            if remaining<=0: raise TimeoutError("Tempo limite do pacote excedido.")
            self.sock.settimeout(remaining)
            chunk=self.sock.recv(n-len(parts))
            if not chunk: break
            parts.extend(chunk)
        return bytes(parts)


def server_status(host,port=25565,timeout=5,protocol=758):
    if not host or len(host.encode())>255 or any(c.isspace() or ord(c)<32 for c in host) or not 1<=port<=65535:
        raise ValueError("Host ou porta inválidos.")
    if not 0<timeout<=30 or not -1<=protocol<=2147483647:
        raise ValueError("Timeout ou protocolo inválido.")
    address=host.encode("utf-8")
    with socket.create_connection((host,port),timeout) as sock:
        started=time.monotonic()
        sock.settimeout(timeout)
        send_packet(sock,b"\x00"+varint(protocol)+varint(len(address))+address+struct.pack(">H",port)+b"\x01")
        send_packet(sock,b"\x00")
        reader=DeadlineReader(sock,started+timeout)
        packetlen=read_varint(reader)
        if not 2<=packetlen<=1024*1024: raise ValueError("Pacote de status inválido.")
        packet=reader.read(packetlen)
        if len(packet)!=packetlen: raise EOFError("Pacote incompleto.")
        import io
        buf=io.BytesIO(packet)
        if read_varint(buf)!=0: raise ValueError("ID do pacote inválido.")
        n=read_varint(buf)
        if n!=len(packet)-buf.tell(): raise ValueError("Comprimento inválido.")
        data=json.loads(buf.read(n))
        if not isinstance(data,dict): raise ValueError("Resposta inesperada.")
        return {"online":True,"version":data.get("version"),"players":data.get("players"),"description":data.get("description"),
                "status_elapsed_ms":round((time.monotonic()-started)*1000,1)}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version",action="version",version=VERSION)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("backup"); a.add_argument("world"); a.add_argument("zip")
    a=sub.add_parser("nether"); a.add_argument("x",type=float); a.add_argument("z",type=float); a.add_argument("direction",choices=["to-nether","to-overworld"])
    a=sub.add_parser("pack"); a.add_argument("path")
    a=sub.add_parser("mods"); a.add_argument("folder")
    a=sub.add_parser("status"); a.add_argument("host"); a.add_argument("--port",type=int,default=25565); a.add_argument("--protocol",type=int,default=758); a.add_argument("--timeout",type=float,default=5)
    a=p.parse_args(argv)
    try:
        result={"backup":lambda:backup(a.world,a.zip),"nether":lambda:nether(a.x,a.z,a.direction),"pack":lambda:resource_pack(a.path),"mods":lambda:export_mods(a.folder),"status":lambda:server_status(a.host,a.port,timeout=a.timeout,protocol=a.protocol)}[a.command]()
        print(json.dumps(result,ensure_ascii=True,indent=2))
        return 1 if isinstance(result,dict) and result.get("valid") is False else 0
    except (ValueError,OSError,EOFError,RuntimeError,zipfile.BadZipFile,zlib.error) as e:
        print(f"Erro: {e}",file=sys.stderr); return 1


if __name__=="__main__": sys.exit(main())
