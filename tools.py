"""ScxttZarek Minecraft Tools v0.1.0-beta — Java Edition."""
import argparse
import json
import math
import os
import socket
import struct
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

VERSION = "0.1.0-beta"


def folder(value):
    p = Path(value).expanduser()
    if not p.is_dir() or p.is_symlink():
        raise ValueError("Diretório inválido.")
    return p.resolve()


def backup(world, destination):
    world = folder(world)
    if not (world / "level.dat").is_file() or (world / "level.dat").is_symlink():
        raise ValueError("A pasta precisa conter level.dat.")
    dest = Path(destination).expanduser().absolute()
    if dest.suffix.lower() != ".zip" or not dest.parent.is_dir():
        raise ValueError("Informe um ZIP em uma pasta existente.")
    dest = dest.parent.resolve() / dest.name
    if dest.is_relative_to(world) or dest.exists() or dest.is_symlink():
        raise ValueError("Destino deve ser novo e ficar fora do mundo.")
    count = 0
    fd, name = tempfile.mkstemp(prefix=".backup-", suffix=".zip", dir=dest.parent)
    os.close(fd)
    temp = Path(name)
    try:
        def fail(e): raise e
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for directory, dirs, names in os.walk(world, onerror=fail, followlinks=False):
                dirs[:] = sorted(d for d in dirs if not (Path(directory)/d).is_symlink() and not getattr(Path(directory)/d,"is_junction",lambda:False)())
                for n in sorted(names):
                    p = Path(directory)/n
                    if p.is_symlink() or not p.is_file(): continue
                    z.write(p, str(p.relative_to(world)).replace(os.sep,"/"))
                    count += 1
        with zipfile.ZipFile(temp) as z:
            if z.testzip() is not None: raise ValueError("CRC inválido no backup.")
        os.link(temp,dest)  # never overwrite an existing ZIP
        return {"archive": str(dest), "files": count, "bytes": dest.stat().st_size}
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
    p = PurePosixPath(name)
    return (not p.is_absolute() and bool(p.parts) and ".." not in p.parts and
            "\\" not in name and ":" not in name and "\x00" not in name)


def small_read(z,name):
    if z.getinfo(name).file_size > 1024*1024:
        raise ValueError(f"Metadados acima de 1 MiB: {name}")
    return z.read(name)


def resource_pack(path):
    p = Path(path).expanduser()
    issues=[]
    try:
        if p.is_dir():
            meta=p/"pack.mcmeta"
            if not meta.is_file() or meta.stat().st_size>1024*1024:
                raise ValueError("pack.mcmeta ausente ou grande demais.")
            data=json.loads(meta.read_bytes())
            assets=(p/"assets").is_dir()
        else:
            with zipfile.ZipFile(p) as z:
                names=z.namelist()
                if not all(safe_zip_name(n) for n in names): issues.append("Caminho inseguro no ZIP.")
                if len(names)!=len(set(names)): issues.append("Entradas duplicadas no ZIP.")
                data=json.loads(small_read(z,"pack.mcmeta"))
                assets=any(n.startswith("assets/") for n in names)
        pack=data.get("pack",{}) if isinstance(data,dict) else {}
        if not isinstance(pack,dict):
            issues.append("Campo pack inválido.")
            pack={}
        fmt=pack.get("pack_format")
        major=pack.get("min_format")
        modern = (type(major) is int and major>0) or (isinstance(major,list) and len(major)==2 and all(type(v) is int and v>=0 for v in major) and major[0]>0)
        if (type(fmt) is not int or fmt<1) and not modern:
            issues.append("pack_format positivo ou min_format necessário.")
        if "description" not in pack: issues.append("Descrição ausente.")
        if not assets: issues.append("Pasta assets ausente.")
    except (KeyError, ValueError, OSError, zipfile.BadZipFile) as e:
        issues.append(str(e))
    return {"valid": not issues, "issues": issues, "scope":"Verificação estrutural, não compatibilidade no jogo."}


def export_mods(path):
    root=folder(path)
    entries=[]
    for p in sorted(root.iterdir()):
        if p.suffix.lower()!=".jar" or not p.is_file() or p.is_symlink(): continue
        entry={"file":p.name,"loader":"unknown","mods":[]}
        try:
            with zipfile.ZipFile(p) as z:
                names=set(z.namelist())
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
        except (KeyError, AttributeError, TypeError, ValueError, OSError, zipfile.BadZipFile) as e:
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
        n |= (b[0]&127)<<(i*7)
        if not b[0]&128: return n
    raise ValueError("VarInt inválido.")


def send_packet(sock,body):
    sock.sendall(varint(len(body))+body)


def server_status(host,port=25565,timeout=5,protocol=758):
    if not host or len(host.encode())>255 or any(c.isspace() for c in host) or not 1<=port<=65535:
        raise ValueError("Host ou porta inválidos.")
    address=host.encode("utf-8")
    with socket.create_connection((host,port),timeout) as sock:
        sock.settimeout(timeout)
        send_packet(sock,b"\x00"+varint(protocol)+varint(len(address))+address+struct.pack(">H",port)+b"\x01")
        send_packet(sock,b"\x00")
        with sock.makefile("rb") as reader:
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
        return {"online":True,"version":data.get("version"),"players":data.get("players"),"description":data.get("description")}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version",action="version",version=VERSION)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("backup"); a.add_argument("world"); a.add_argument("zip")
    a=sub.add_parser("nether"); a.add_argument("x",type=float); a.add_argument("z",type=float); a.add_argument("direction",choices=["to-nether","to-overworld"])
    a=sub.add_parser("pack"); a.add_argument("path")
    a=sub.add_parser("mods"); a.add_argument("folder")
    a=sub.add_parser("status"); a.add_argument("host"); a.add_argument("--port",type=int,default=25565); a.add_argument("--protocol",type=int,default=758)
    a=p.parse_args(argv)
    try:
        result={"backup":lambda:backup(a.world,a.zip),"nether":lambda:nether(a.x,a.z,a.direction),"pack":lambda:resource_pack(a.path),"mods":lambda:export_mods(a.folder),"status":lambda:server_status(a.host,a.port,protocol=a.protocol)}[a.command]()
        print(json.dumps(result,ensure_ascii=True,indent=2))
        return 1 if isinstance(result,dict) and result.get("valid") is False else 0
    except (ValueError,OSError,EOFError) as e:
        print(f"Erro: {e}",file=sys.stderr); return 1


if __name__=="__main__": sys.exit(main())
