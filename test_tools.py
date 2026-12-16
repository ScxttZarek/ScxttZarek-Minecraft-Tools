import io
import json
import socket
import tempfile
import threading
import struct
import time
from unittest.mock import patch
import unittest
import zipfile
from pathlib import Path
from tools import *


class MinecraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def test_backup_verified(self):
        world=self.root/"world"; world.mkdir()
        (world/"level.dat").write_bytes(b"test"); (world/"region").mkdir(); (world/"region"/"r.0.0.mca").write_bytes(b"region")
        dest=self.root/"out.zip"
        self.assertEqual(backup(world,dest)["files"],2)
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip()); self.assertEqual(z.read("region/r.0.0.mca"),b"region")
        with self.assertRaises(ValueError): backup(world,dest)
    def test_backup_inside_world(self):
        (self.root/"level.dat").touch()
        with self.assertRaises(ValueError): backup(self.root,self.root/"out.zip")
    def test_invalid_world(self):
        with self.assertRaises(ValueError): backup(self.root,self.root/"out.zip")
    def test_nether(self):
        self.assertEqual(nether(80,-40,"to-nether"),{"x":10,"z":-5})
        self.assertEqual(nether(10,-5,"to-overworld"),{"x":80,"z":-40})
        with self.assertRaises(ValueError): nether(float("nan"),0,"to-nether")
    def pack(self, name, malicious=False):
        p=self.root/name
        with zipfile.ZipFile(p,"w") as z:
            z.writestr("pack.mcmeta",json.dumps({"pack":{"pack_format":15,"description":"Test"}}))
            z.writestr("assets/minecraft/test.txt","test")
            if malicious: z.writestr("../bad","bad")
        return p
    def test_pack_zip(self):
        self.assertTrue(resource_pack(self.pack("valid.zip"))["valid"])
    def test_pack_malicious_path(self):
        self.assertFalse(resource_pack(self.pack("unsafe.zip",True))["valid"])
    def test_pack_folder(self):
        (self.root/"pack.mcmeta").write_text('{"pack":{"pack_format":15,"description":"Test"}}')
        (self.root/"assets").mkdir()
        self.assertTrue(resource_pack(self.root)["valid"])
    def test_bad_pack(self):
        p=self.root/"bad.zip"; p.write_bytes(b"bad")
        self.assertFalse(resource_pack(p)["valid"])
    def test_mods(self):
        with zipfile.ZipFile(self.root/"fabric.jar","w") as z: z.writestr("fabric.mod.json",'{"id":"abc","version":"1.2"}')
        with zipfile.ZipFile(self.root/"forge.jar","w") as z: z.writestr("META-INF/mods.toml",'[[mods]]\nmodId="xyz"\nversion="2"')
        (self.root/"broken.jar").write_bytes(b"bad")
        results={x["file"]:x for x in export_mods(self.root)}
        self.assertEqual(results["fabric.jar"]["mods"][0]["id"],"abc")
        self.assertEqual(results["forge.jar"]["mods"][0]["version"],"2")
        self.assertIn("error",results["broken.jar"])
    def test_varint(self):
        for n in [0,1,127,128,255,65535,2147483647]:
            self.assertEqual(read_varint(io.BytesIO(varint(n))),n)
        with self.assertRaises(ValueError): read_varint(io.BytesIO(b"\x80"*6))
    def test_server_status_local(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1",0)); server.listen()
            def serve():
                with server.accept()[0] as s:
                    with s.makefile("rb") as r:
                        a=r.read(read_varint(r)); b=r.read(read_varint(r))
                        if not (a.startswith(b"\x00") and b==b"\x00"): return
                    raw=json.dumps({"version":{"name":"Test"},"players":{"online":2,"max":10}}).encode()
                    send_packet(s,b"\x00"+varint(len(raw))+raw)
            t=threading.Thread(target=serve,daemon=True); t.start()
            result=server_status("127.0.0.1",server.getsockname()[1])
            t.join(1); self.assertEqual(result["players"]["online"],2)

    def test_backup_reports_skipped_links(self):
        world=self.root/"world";world.mkdir();(world/"level.dat").write_bytes(b"data")
        outside=self.root/"outside";outside.mkdir();(outside/"secret").touch()
        try: (world/"link").symlink_to(outside,target_is_directory=True)
        except (NotImplementedError,OSError): self.skipTest("Symlinks unavailable.")
        result=backup(world,self.root/"out.zip")
        self.assertEqual(result["skipped"],["link"])
        with zipfile.ZipFile(self.root/"out.zip") as z: self.assertEqual(z.namelist(),["level.dat"])

    def test_backup_detects_mutating_world(self):
        world=self.root/"world";world.mkdir();(world/"level.dat").write_bytes(b"data")
        orig=zipfile.ZipFile.write
        def mutate(instance,src,arcname=None,*a,**kw):
            orig(instance,src,arcname,*a,**kw)
            Path(src).write_bytes(b"changed")
        dest=self.root/"out.zip"
        with patch.object(zipfile.ZipFile,"write",mutate):
            with self.assertRaises(ValueError): backup(world,dest)
        self.assertFalse(dest.exists())
        self.assertFalse(any(self.root.glob(".backup-*")))

    def test_backup_large_binary_roundtrip(self):
        world=self.root/"world";world.mkdir();data=os.urandom(1024*1024)
        (world/"level.dat").write_bytes(data)
        backup(world,self.root/"real.zip")
        with zipfile.ZipFile(self.root/"real.zip") as z: self.assertEqual(z.read("level.dat"),data)

    def test_backup_new_file_detected(self):
        world=self.root/"world";world.mkdir();(world/"level.dat").write_bytes(b"data")
        orig=zipfile.ZipFile.write
        def mutate(instance,src,arcname=None,*a,**kw):
            orig(instance,src,arcname,*a,**kw)
            (world/"new.dat").touch()
        with patch.object(zipfile.ZipFile,"write",mutate):
            with self.assertRaises(ValueError): backup(world,self.root/"out.zip")
        self.assertFalse((self.root/"out.zip").exists())

    def test_pack_empty_or_dot_segments(self):
        for name in ["assets/a//b","assets/./b","/etc/passwd","assets/../b","assets\\b","C:/bad","assets//"]:
            self.assertFalse(safe_zip_name(name),name)
        self.assertTrue(safe_zip_name("assets/minecraft/"))
        self.assertTrue(safe_zip_name("assets/minecraft/item/test.json"))

    def test_pack_modern_range(self):
        p=self.root/"pack.mcmeta";(self.root/"assets").mkdir()
        p.write_text(json.dumps({"pack":{"min_format":[65,0],"max_format":[66,1],"description":"Test"}}))
        self.assertTrue(resource_pack(self.root)["valid"])
        p.write_text(json.dumps({"pack":{"min_format":[65,0],"max_format":[64,0],"description":"Test"}}))
        self.assertFalse(resource_pack(self.root)["valid"])
        p.write_text(json.dumps({"pack":{"min_format":65,"description":"Test"}}))
        self.assertFalse(resource_pack(self.root)["valid"])

    def test_pack_large_metadata(self):
        path=self.root/"huge.zip"
        with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("pack.mcmeta","x"*(1024*1024+1))
        self.assertFalse(resource_pack(path)["valid"])

    def test_pack_encrypted_metadata(self):
        path=self.pack("locked.zip")
        data=bytearray(path.read_bytes())
        i=data.find(b"PK\x01\x02")
        self.assertGreaterEqual(i,0)
        flag=struct.unpack_from("<H",data,i+8)[0]
        struct.pack_into("<H",data,i+8,flag|1)
        path.write_bytes(data)
        result=resource_pack(path)
        self.assertFalse(result["valid"])
        self.assertIn("criptografados",result["issues"][0])

    def test_mods_neoforge_and_quilt(self):
        with zipfile.ZipFile(self.root/"neo.jar","w") as z: z.writestr("META-INF/neoforge.mods.toml",'[[mods]]\nmodId="neo"\nversion="1"')
        with zipfile.ZipFile(self.root/"quilt.jar","w") as z: z.writestr("quilt.mod.json",'{"quilt_loader":{"id":"q","version":"2"}}')
        results={x["file"]:x for x in export_mods(self.root)}
        self.assertEqual(results["neo.jar"]["loader"],"NeoForge")
        self.assertEqual(results["quilt.jar"]["mods"][0]["id"],"q")

    def test_mods_unknown_and_invalid_shape(self):
        with zipfile.ZipFile(self.root/"unknown.jar","w") as z: z.writestr("README","x")
        with zipfile.ZipFile(self.root/"wrong.jar","w") as z: z.writestr("fabric.mod.json","[]")
        results={x["file"]:x for x in export_mods(self.root)}
        self.assertEqual(results["unknown.jar"]["loader"],"unknown")
        self.assertIn("error",results["wrong.jar"])

    def test_varint_32bit_limit(self):
        self.assertEqual(read_varint(io.BytesIO(varint(-1))),0xffffffff)
        with self.assertRaises(ValueError): read_varint(io.BytesIO(b"\xff\xff\xff\xff\x10"))

    def test_status_invalid_args(self):
        for kwargs in ({"timeout":0},{"timeout":31},{"protocol":-2},{"port":0}):
            with self.assertRaises(ValueError): server_status("127.0.0.1",**kwargs)

    def test_status_short_and_malformed_packets(self):
        for packet in (b"\x01",varint(2000000),b"\x02\x01\x00",b"\x06\x00\x05{}"):
            with self.subTest(packet=packet),socket.socket() as server:
                server.bind(("127.0.0.1",0));server.listen()
                def serve():
                    with server.accept()[0] as sock:
                        with sock.makefile("rb") as reader:
                            reader.read(read_varint(reader));reader.read(read_varint(reader))
                        sock.sendall(packet)
                t=threading.Thread(target=serve,daemon=True);t.start()
                with self.assertRaises((ValueError,EOFError)): server_status("127.0.0.1",server.getsockname()[1],timeout=2)
                t.join(2)

    def test_status_deadline(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1",0));server.listen()
            def serve():
                with server.accept()[0] as sock:
                    with sock.makefile("rb") as reader:
                        reader.read(read_varint(reader));reader.read(read_varint(reader))
                    time.sleep(.5)
            t=threading.Thread(target=serve,daemon=True);t.start()
            with self.assertRaises(TimeoutError): server_status("127.0.0.1",server.getsockname()[1],timeout=.15)
            t.join(1)


if __name__=="__main__": unittest.main()
