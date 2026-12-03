"""Client de la console : sysmodule TOTK Crowd Control (mode « native », port 6500) ou sys-botbase (port 6000).

Les deux parlent le même protocole texte (lignes terminées par \\r\\n). Différences :
  * native   : le client envoie `hello`, puis chaque commande reçoit « OK » ou « ERR message » ;
               en plus : pokeMain avec ttl, restoreAll, filterStart/Stop, getStatus.
  * botbase  : les commandes d'action (poke, click...) ne reçoivent aucune réponse.
"""
import asyncio


class SwitchError(Exception):
    pass


def _hex_bytes(text):
    text = text.strip()
    if text.lower().startswith("0x"):
        text = text[2:]
    try:
        return bytes.fromhex(text)
    except ValueError as exc:
        raise SwitchError(f"réponse hexadécimale invalide : {text[:40]!r}") from exc


class SwitchLink:
    def __init__(self, host, port=6500, timeout=3.0, click_sleep_ms=70, loop_sleep_ms=10, mode=None, token=""):
        self.token = token
        self.host, self.port, self.timeout = host, port, timeout
        self.click_sleep_ms, self.loop_sleep_ms = click_sleep_ms, loop_sleep_ms
        self.mode = mode or ("botbase" if port == 6000 else "native")
        self.native = self.mode == "native"
        self.version = ""
        self._reader = self._writer = None
        self._lock = asyncio.Lock()

    @property
    def connected(self):
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self):
        await self.close()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout)
        except (OSError, asyncio.TimeoutError) as exc:
            self._reader = self._writer = None
            raise SwitchError(f"connexion impossible à {self.host}:{self.port}") from exc
        if self.native:
            reply = await self._ask(f"hello {self.token}" if self.token else "hello")
            if not reply.startswith("totk-cc"):
                await self.close()
                raise SwitchError(f"{self.host}:{self.port} n'est pas le sysmodule TOTK Crowd Control ({reply[:30]!r})")
            self.version = reply
            await self._tell(f"configure buttonClickSleepTime {self.click_sleep_ms}")
        else:
            await self._tell(f"configure mainLoopSleepTime {self.loop_sleep_ms}")
            await self._tell(f"configure buttonClickSleepTime {self.click_sleep_ms}")

    async def close(self):
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:
                pass
        self._reader = self._writer = None

    async def _exchange(self, line, expect_reply):
        async with self._lock:
            if not self.connected:
                raise SwitchError("console non connectée")
            try:
                self._writer.write((line + "\r\n").encode())
                await asyncio.wait_for(self._writer.drain(), self.timeout)
                if not expect_reply:
                    return None
                raw = await asyncio.wait_for(self._reader.readline(), self.timeout)
            except (OSError, asyncio.TimeoutError) as exc:
                await self.close()
                raise SwitchError(f"pas de réponse à « {line.split()[0]} »") from exc
            if not raw:
                await self.close()
                raise SwitchError("connexion fermée par la console")
            return raw.decode(errors="replace").strip()

    async def _tell(self, line):
        """Commande d'action. En mode natif, on attend « OK » et on lève l'erreur de la console sinon."""
        reply = await self._exchange(line, self.native)
        if self.native:
            if reply.startswith("ERR"):
                raise SwitchError(reply[4:] or "refusé par la console")
            if not reply.startswith("OK"):
                await self.close()
                raise SwitchError(f"réponse inattendue : {reply[:40]!r}")
        return reply

    async def _ask(self, line):
        reply = await self._exchange(line, True)
        if reply.startswith("ERR"):
            raise SwitchError(reply[4:] or "refusé par la console")
        return reply

    # -- lecture d'état ------------------------------------------------------------------
    async def get_title_id(self):
        return (await self._ask("getTitleID")).upper().removeprefix("0X").zfill(16)

    async def get_build_id(self):
        return (await self._ask("getBuildID")).upper().removeprefix("0X")

    async def get_main_base(self):
        return int(await self._ask("getMainNsoBase"), 16)

    async def get_version(self):
        return await self._ask("getVersion")

    async def get_status(self):
        return dict(kv.split("=", 1) for kv in (await self._ask("getStatus")).split() if "=" in kv)

    # -- mémoire -------------------------------------------------------------------------
    async def peek_main(self, offset, size):
        data = _hex_bytes(await self._ask(f"peekMain 0x{offset:X} {size}"))
        if len(data) != size:
            raise SwitchError("lecture incomplète")
        return data

    async def poke_main(self, offset, data, ttl_ms=None):
        """ttl_ms (mode natif) : la console remet l'original d'elle-même si le PC disparaît."""
        extra = f" {int(ttl_ms)}" if ttl_ms and self.native else ""
        await self._tell(f"pokeMain 0x{offset:X} 0x{data.hex().upper()}{extra}")

    async def pointer_all(self, chain):
        args = " ".join(f"0x{c:X}" for c in chain)
        addr = int(await self._ask(f"pointerAll {args}"), 16)
        if not 0x1000 < addr < 0x1_0000_0000_00:
            raise SwitchError(f"adresse hors plage : {addr:#x}")
        return addr

    async def peek_abs(self, addr, size):
        data = _hex_bytes(await self._ask(f"peekAbsolute 0x{addr:X} {size}"))
        if len(data) != size:
            raise SwitchError("lecture incomplète")
        return data

    async def poke_abs(self, addr, data):
        await self._tell(f"pokeAbsolute 0x{addr:X} 0x{data.hex().upper()}")

    # -- manette virtuelle ---------------------------------------------------------------
    async def click_seq(self, sequence):
        await self._tell(f"clickSeq {sequence}")

    async def click_cancel(self):
        await self._tell("clickCancel")

    async def stick_neutral(self):
        await self._tell("setStick LEFT 0 0")
        await self._tell("setStick RIGHT 0 0")

    async def release(self, button):
        await self._tell(f"release {button}")

    # -- fonctions du sysmodule natif uniquement ---------------------------------------------
    async def restore_all(self):
        if not self.native:
            raise SwitchError("restoreAll n'existe qu'avec le sysmodule natif")
        return int((await self._tell("restoreAll")).split()[-1] or 0)

    async def filter_start(self, fid, ttl_ms, hz, chain, vmin=-1e9, vmax=1e9, scale_pos=1.0, scale_neg=1.0):
        if not self.native:
            raise SwitchError("les filtres embarqués n'existent qu'avec le sysmodule natif")
        args = " ".join(f"0x{c:X}" for c in chain)
        await self._tell(f"filterStart {int(fid)} {int(ttl_ms)} {int(hz)} {vmin:.6g} {vmax:.6g} {scale_pos:.6g} {scale_neg:.6g} {args}")

    async def filter_stop(self, fid):
        await self._tell(f"filterStop {int(fid)}")

    async def filter_stop_all(self):
        await self._tell("filterStopAll")
