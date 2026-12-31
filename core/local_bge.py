"""Isolated offline CPU retrieval using the plugin's stable ONNX Runtime C API."""
from array import array
from contextlib import contextmanager, ExitStack
import ctypes as C
import importlib.util
import json
import math
import multiprocessing
import os
import platform
import sys
import time

from .plugins import runtime_tag, verify_files

P, I, N, S = C.c_void_p, C.c_int, C.c_size_t, C.c_char_p
Ptr = C.POINTER
ERROR='语义模型加载失败，请检查插件、可用内存和系统架构，或改用关键词检索。'


def _load(root):
    arch=runtime_tag()
    folder=root/'runtime'/arch
    if sys.platform=='win32':
        tokenizer, library='tokenizers.pyd','onnxruntime.dll'
    elif sys.platform=='darwin':
        cpu='arm64' if platform.machine().lower() in ('arm64','aarch64') else 'x64'
        tokenizer, library='tokenizers-'+cpu+'.so','libonnxruntime.dylib'
    else:
        tokenizer, library='tokenizers.so','libonnxruntime.so'
    os.environ['TOKENIZERS_PARALLELISM']='false'
    spec=importlib.util.spec_from_file_location('tokenizers',folder/tokenizer)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Tokenizer.from_file(str(root/'tokenizer.json')), C.CDLL(str(folder/library))


class _Session:
    """The ordinal indices below are stable in OrtApi v17 (onnxruntime_c_api.h)."""
    def __init__(self, dll, file):
        self.dll=dll
        dll.OrtGetApiBase.restype=Ptr(P)
        get=C.CFUNCTYPE(Ptr(P),C.c_uint32)(dll.OrtGetApiBase()[0])
        table=get(17)
        if not table:
            raise RuntimeError(ERROR)

        def fn(index,result,*args):
            return C.CFUNCTYPE(result,*args)(table[index])

        free_status=fn(93,None,P)
        def bind(index,*args):
            call=fn(index,P,*args)
            def checked(*values):
                status=call(*values)
                if status:
                    free_status(status)
                    raise RuntimeError(ERROR)
            return checked

        self.resources=ExitStack()
        def create(idx,release,args,values):
            dest=P()
            bind(idx,*args,Ptr(P))(*values,C.byref(dest))
            self.resources.callback(fn(release,None,P),dest)
            return dest
        try:
            env=create(3,92,(I,S),(3,b'Moect'))
            bind(6,P)(env)  # DisableTelemetryEvents
            options=create(10,100,(),())
            bind(24,P,I)(options,min(4,max(1,(os.cpu_count() or 4)//2)))
            bind(25,P,I)(options,1)
            bind(23,P,I)(options,99)
            name=C.c_wchar_p if os.name=='nt' else S
            path=str(file) if os.name=='nt' else os.fsencode(file)
            self.session=create(7,95,(P,name,P),(env,path,options))
            self.cpu=create(69,94,(I,I),(1,0))
            allocator=P()
            bind(78,Ptr(P))(C.byref(allocator))
            def names(idx):
                n=N()
                bind(idx,P,Ptr(N))(self.session,C.byref(n))
                if not 1<=n.value<=8:
                    raise ValueError(ERROR)
                values=[]
                for i in range(n.value):
                    text=P()
                    bind(idx+6,P,N,P,Ptr(P))(self.session,i,allocator,C.byref(text))
                    values.append(C.string_at(text))
                    bind(76,P,P)(allocator,text)
                return values
            self.inputs=names(30)
            outputs=names(31)
            self.output=next((v for v in (b'sentence_embedding',b'logits',b'last_hidden_state') if v in outputs),outputs[0])
            self.tensor=bind(49,P,P,N,Ptr(C.c_int64),N,I,Ptr(P))
            self.run=bind(9,P,P,Ptr(S),Ptr(P),N,Ptr(S),N,Ptr(P))
            self.shape=bind(65,P,Ptr(P))
            self.element=bind(60,P,Ptr(I))
            self.length=bind(64,P,Ptr(N))
            self.values=bind(51,P,Ptr(P))
            self.free_value=fn(96,None,P)
            self.free_shape=fn(99,None,P)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.resources.close()

    def infer(self,encoded,rank=False):
        n,width=len(encoded),max(len(t.ids) for t in encoded)
        data={b'input_ids':array('q'), b'attention_mask':array('q'),b'token_type_ids':array('q')}
        for t in encoded:
            extra=width-len(t.ids)
            data[b'input_ids'].extend(t.ids+[1]*extra)
            data[b'attention_mask'].extend(t.attention_mask+[0]*extra)
            data[b'token_type_ids'].extend(t.type_ids+[0]*extra)
        shape=(C.c_int64*2)(n,width)
        with ExitStack() as cleanup:
            tensors=[]
            for name in self.inputs:
                buffer=data[name]
                value=P()
                self.tensor(self.cpu,buffer.buffer_info()[0],len(buffer)*8,shape,2,7,C.byref(value))
                cleanup.callback(self.free_value,value)
                tensors.append(value)
            out=P()
            self.run(self.session,None,(S*len(tensors))(*self.inputs),(P*len(tensors))(*tensors),
                     len(tensors),(S*1)(self.output),1,C.byref(out))
            cleanup.callback(self.free_value,out)
            info=P()
            self.shape(out,C.byref(info))
            cleanup.callback(self.free_shape,info)
            count,element,raw=N(),I(),P()
            self.length(info,C.byref(count))
            self.element(info,C.byref(element))
            if element.value!=1 or (count.value!=n if rank else count.value not in (n*1024,n*width*1024)):
                raise ValueError(ERROR)
            self.values(out,C.byref(raw))
            numbers=C.cast(raw,Ptr(C.c_float))
            if rank:
                return numbers[:n]
            stride=count.value//n
            vectors=[]
            for i in range(n):
                vector=numbers[i*stride:i*stride+1024]
                norm=math.sqrt(sum(v*v for v in vector))
                if not norm or not math.isfinite(norm):
                    raise ValueError(ERROR)
                vectors.append([v/norm for v in vector])
            return vectors


def _worker(pipe,root,spec):
    session=None
    try:
        verify_files(root,spec)
        tokenizer,lib=_load(root)
        previous=None
        while True:
            data=pipe.recv_bytes(1024*1024)
            if not data:
                break
            query,texts=json.loads(data)
            rank=query is not None
            if previous!=rank:
                if session:
                    session.close()
                session=_Session(lib,root/('rerank.int8.onnx' if rank else 'bge.int8.onnx'))
                tokenizer.enable_truncation(max_length=512)
                previous=rank
            results=[]
            # Bound attention memory even for long multilingual messages.
            for start in range(0,len(texts),4):
                encoded=[tokenizer.encode(query,text) if rank else tokenizer.encode(text) for text in texts[start:start+4]]
                results.extend(session.infer(encoded, rank))
            pipe.send_bytes(json.dumps(results,separators=(',',':'),allow_nan=False).encode())
    except (EOFError, OSError, RuntimeError, ValueError, ImportError,KeyError,AttributeError):
        pass
    finally:
        if session:
            session.close()
        pipe.close()


@contextmanager
def open_model(manager,check):
    with manager.reading('plus-bge') as (root,spec):
        context=multiprocessing.get_context('spawn')
        parent,child=context.Pipe()
        proc=context.Process(target=_worker,args=(child,root,spec),daemon=True)
        with child:
            proc.start()

        def predict(texts,query=None):
            check()
            manager.access.require('plus-bge')
            try:
                parent.send_bytes(json.dumps([query,texts],ensure_ascii=False).encode())
                limit=time.monotonic()+180
                while not parent.poll(.15):
                    check()
                    manager.access.require('plus-bge')
                    if not proc.is_alive() or time.monotonic()>limit:
                        raise TimeoutError()
                return json.loads(parent.recv_bytes(4*1024*1024))
            except (EOFError,OSError,RuntimeError) as exc:
                raise ValueError(ERROR) from exc
        try:
            yield predict
        finally:
            try:
                parent.send_bytes(b'')
            except (OSError,EOFError):
                pass
            parent.close()
            proc.join(timeout=.6)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=2)
            if not proc.is_alive():
                proc.close()
