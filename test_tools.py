import io
import json
import socket
import tempfile
import threading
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


if __name__=="__main__": unittest.main()
