"""Local CLI composition root."""
import argparse
import json
import logging
from pathlib import Path
from collection.paper_downloader import acquire_pdf
from core.ingestion_service import IngestionService
from reader.pdf_reader import PDFReader, horizontal_fragments
from storage.source_storage import LocalSourceStore
from storage.document_repository import SQLiteRepository
from storage.structure_repository import StructureRepository
from document.structure_parser import StructureParser
from document.integrated_parser import IntegratedParser
from dataclasses import asdict
from collections import Counter


def main():
    p = argparse.ArgumentParser(description='Research App v0.4')
    p.add_argument('--workspace', type=Path, default=Path('workspace'))
    commands = p.add_subparsers(dest='command', required=True)
    local = commands.add_parser('ingest'); local.add_argument('pdf',type=Path)
    download = commands.add_parser('download'); download.add_argument('url')
    render = commands.add_parser('render'); render.add_argument('sha256'); render.add_argument('page',type=int); render.add_argument('output',type=Path); render.add_argument('--dpi',type=int,default=144); render.add_argument('--bbox',nargs=4,type=float)
    layout = commands.add_parser('layout'); layout.add_argument('sha256'); layout.add_argument('page',type=int); layout.add_argument('output',type=Path)
    structure = commands.add_parser("structure"); structure.add_argument("raw_run_id"); structure.add_argument("--parser", choices=("legacy", "integrated"), default="legacy")
    show = commands.add_parser("show-structure"); show.add_argument("structure_run_id")
    evidence = commands.add_parser("show-evidence"); evidence.add_argument("structure_run_id"); evidence.add_argument("--page", type=int)
    args = p.parse_args()
    try:
        store = LocalSourceStore(args.workspace/'sources')
        repo = SQLiteRepository(args.workspace/'research.sqlite3')
        reader = PDFReader()
        service = IngestionService(store,repo,reader)
        if args.command=='ingest':
            print(json.dumps(service.ingest(args.pdf),indent=2))
        elif args.command=='download':
            with acquire_pdf(args.url) as (path, acquisition):
                print(json.dumps(service.ingest(path,acquisition),indent=2))
        elif args.command=='structure':
            structures=StructureRepository(repo); parser=IntegratedParser() if args.parser == "integrated" else StructureParser()
            run=structures.start(args.raw_run_id,parser.name,parser.version,parser.configuration())
            try:
                pages = repo.read_pages(args.raw_run_id)
                if args.parser == 'integrated':
                    source = repo.source_for_run(args.raw_run_id, reader.info)
                    path = store.resolve(source)
                    inputs = ((page, detail, horizontal_fragments(detail)) for page,detail in reader.pages_with_detail(path))
                    doc,parser_issues,evidence = parser.parse(run,args.raw_run_id,pages,inputs)
                    store.resolve(source)
                    issues=structures.complete(doc,parser_issues,evidence=evidence)
                else:
                    doc,parser_issues=parser.parse(run,args.raw_run_id,pages)
                    issues=structures.complete(doc,parser_issues)
            except Exception as exc:
                structures.fail(run,exc); raise
            failed=any(i.severity=='ERROR' for i in issues)
            print(json.dumps({'structure_run_id':run,'status':'FAILED' if failed else 'SUCCEEDED','objects':len(doc.objects),'types':dict(Counter(o.kind.value for o in doc.objects)), 'issues':dict(Counter(i.code for i in issues))},indent=2))
            if failed: return 1
        elif args.command=='show-structure':
            print(json.dumps(asdict(StructureRepository(repo).load(args.structure_run_id)),ensure_ascii=False,indent=2))
        elif args.command=='show-evidence':
            print(json.dumps(StructureRepository(repo).load_evidence(args.structure_run_id,args.page),ensure_ascii=False,indent=2))
        elif args.command=='render':
            data = reader.render(store.resolve(repo.source(args.sha256)),args.page,dpi=args.dpi,bbox=args.bbox)
            with args.output.open('xb') as f: f.write(data)
        elif args.command=='layout':
            data = reader.detailed_layout(store.resolve(repo.source(args.sha256)),args.page)
            with args.output.open('x',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False)
    except Exception as exc:
        logging.error('%s: %s',type(exc).__name__,exc)
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
