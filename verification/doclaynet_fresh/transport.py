"""Bounded sequential transport for the R1D21 acquisition only."""
import math
import re
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError,URLError
from http.client import IncompleteRead,RemoteDisconnected

from verification.doclaynet_audit.runner import RangeReader,request,require
from verification.doclaynet_acquisition.runner import download

RETRYABLE={429,500,502,503,504}


def server_delay(headers,now):
    delays=[]
    value=headers.get("Retry-After")
    if value:
        try:
            delays.append(float(value))
        except ValueError:
            dt=parsedate_to_datetime(value)
            if dt.tzinfo is None:
                dt=dt.replace(tzinfo=timezone.utc)
            delays.append(dt.timestamp()-now)
    # Hugging Face RateLimit uses remaining r and reset t (relative seconds).
    rate=headers.get("RateLimit","")
    remaining=re.search(r'(?:^|[;, ]+)r\s*=\s*(\d+)',rate)
    reset=re.search(r'(?:^|[;, ]+)t\s*=\s*(\d+)',rate)
    if remaining and reset and int(remaining.group(1))==0:
        delays.append(float(reset.group(1)))
    require(all(math.isfinite(d) for d in delays),"Invalid server retry delay")
    return max([0.0,*delays])


class Transport:
    def __init__(self,*,sleep=time.sleep,clock=time.monotonic,wall=time.time,interval=1.5,max_retries=6,wait_budget=1800,max_delay=600):
        self.sleep=sleep
        self.clock=clock
        self.wall=wall
        self.interval=interval
        self.max_retries=max_retries
        self.wait_budget=wait_budget
        self.max_delay=max_delay
        self.last=None
        self.retries=0
        self.retry_wait=0.0

    def pace(self):
        now=self.clock()
        if self.last is not None:
            self.sleep(max(0,self.interval-(now-self.last)))
        self.last=self.clock()

    def call(self,operation):
        for attempt in range(self.max_retries+1):
            self.pace()
            try:
                return operation()
            except HTTPError as exc:
                if exc.code not in RETRYABLE or attempt==self.max_retries:
                    exc.close()
                    raise
                try:
                    required=server_delay(exc.headers or {},self.wall())
                finally:
                    exc.close()
                kind="HTTP_"+str(exc.code)
            except (URLError,TimeoutError,ConnectionError,IncompleteRead,RemoteDisconnected) as exc:
                if attempt==self.max_retries:
                    raise
                required=0
                kind=type(exc).__name__
            delay=max(required,min(300,15*2**attempt))
            require(delay<=self.max_delay and self.retry_wait+delay<=self.wait_budget,"Server retry delay exceeds bounded transport budget")
            self.retries+=1
            self.retry_wait+=delay
            print(f"transport_retry={kind} attempt={attempt+1} delay_seconds={delay}",flush=True)
            self.sleep(delay)
        raise AssertionError("Unreachable transport state")


class PacedRangeReader(RangeReader):
    def __init__(self,url,size,budget,transport):
        super().__init__(url,size,budget)
        self.transport=transport

    def read(self,n=-1):
        remaining=max(0,self.size-self.pos)
        n=remaining if n<0 else min(n,remaining)
        if not n:
            return b""
        require(n<=self.budget[0],"Range scan budget exhausted")
        start=self.pos
        end=start+n-1
        def transfer():
            with request(self.url,Range=f"bytes={start}-{end}",**{"Accept-Encoding":"identity"}) as response:
                require(response.status==206,"Server did not honor range")
                require(response.headers.get("Content-Range")==f"bytes {start}-{end}/{self.size}","Incorrect byte range")
                data=response.read(n+1)
            if len(data)<n:
                raise IncompleteRead(data,n-len(data))
            require(len(data)==n,"Range length mismatch")
            return data
        data=self.transport.call(transfer)
        self.pos+=n
        self.budget[0]-=n
        return data


def verified_download(transport,url,destination,sha,size):
    require(not destination.exists(),"Download target already exists")
    def attempt():
        try:
            return download(url,destination,sha,size)
        except BaseException:
            # Never retain partially verified bytes; integrity errors are not retried.
            destination.unlink(missing_ok=True)
            raise
    return transport.call(attempt)
