#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from ._error import ToaError
from ._toa import Toa
from .utils import InputInfo, OutputInfo


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="toa",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # basic
  %(prog)s document.pdf

  # output content to filename
  %(prog)s document.pdf -o pdf.html

  # fetch remote resource
  %(prog)s https://example.org/html

  # Enable advanced features
  %(prog)s readme.md --mermaid --formula --highlight

  # Output to standard output
  cat pdf.pdf | %(prog)s
            """,
    )

    parser.add_argument('file', nargs="?", help="Input source")
    # input options
    input_group = parser.add_argument_group(title="Input options")
    input_group.add_argument("-e", "--extension", help="File extension (e.g., .pdf, .mp3)")
    input_group.add_argument("-m", "--mime-type", help="MIME type of the input file (e.g., application/pdf, audio/mpeg). If the `--extension` is already specified, the MIME type does not need to be specified.")
    input_group.add_argument("--is-text", action="store_true", help="The file is a text file")
    input_group.add_argument("--encoding", help="Only text files are supported, character set for non-text files is meaningless (default: utf-8)")
    input_group.add_argument("--max-bytes", type=int, default=None, metavar="N", help="Reject inputs larger than N bytes")
    # output options
    output_group = parser.add_argument_group(title="Output options")
    output_group.add_argument("-o", "--output", help="Output file (default: stdout)")
    output_group.add_argument("--engine", help="Engine to use")
    output_group.add_argument("--wrapper", help="Method name used to wrap HTML content (a built-in wrapper named `default`)")
    output_group.add_argument("--mermaid", action="store_true", help="Enable Mermaid diagram rendering")
    output_group.add_argument("--highlight", action="store_true", help="Enable highlight")
    output_group.add_argument("--formula", action="store_true", help="Enable mathematical formula rendering")
    output_group.add_argument("--source-url", help="Source file address. An address accessible on a webpage. This parameter is required for some file types, such as PDF, MP3, etc.")
    output_group.add_argument("--allow-raw-html", action="store_true", help="Allow raw HTML embedded in Markdown/txt to pass through unescaped (default: escaped). Only use for trusted sources.")
    output_group.add_argument("--list-converters", action="store_true", help="List converter description information")

    args = parser.parse_args()

    toa = Toa(max_bytes=args.max_bytes)

    if args.list_converters:
        for item in list(toa.list_converters()):
            print(f"  - {item.name}: {item.description}")
        sys.exit(0)

    # Check if the flow information is empty.
    b = all([args.extension is None, args.mime_type is None])

    if b:
        """Only text files are supported, character set for non-text files is meaningless."""
        args.is_text = None
        args.encoding = None

    input_info = InputInfo(
        extension=args.extension,
        mime_type=args.mime_type,
        is_text=args.is_text,
        encoding=args.encoding,
    )
    output_info = OutputInfo(
        wrapper=args.wrapper,
        mermaid=args.mermaid,
        highlight=args.highlight,
        formula=args.formula,
        engine=args.engine,
        filename=args.output,
        source_url=args.source_url,
    )

    extra_kwargs = {"escape_html": False} if args.allow_raw_html else {}

    try:
        if args.file is None or args.file == "-":
            result = toa.convert_stdin_stream(
                sys.stdin.buffer,
                input_info=input_info if input_info and not input_info.is_empty else None,
                output_info=output_info,
                **extra_kwargs,
            )
        else:
            result = toa.convert(
                args.file,
                input_info=input_info if input_info and not input_info.is_empty else None,
                output_info=output_info,
                **extra_kwargs,
            )
    except (ToaError, FileNotFoundError) as e:
        print(f"toa: error: {e}", file=sys.stderr)
        sys.exit(1)

    if args.output:
        Path(args.output).write_text(result.content, encoding=args.encoding or "utf-8")
    else:
        print(result.content)


if __name__ == "__main__":
    main()
