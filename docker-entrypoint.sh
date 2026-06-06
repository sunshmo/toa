#!/bin/bash
case "$1" in
    toa)
        exec toa "${@:2}"
        ;;
    toa-mcp)
        exec toa-mcp "${@:2}"
        ;;
    *)
        echo "Usage: $0 {toa|toa-mcp}"
        exit 1
        ;;
esac
