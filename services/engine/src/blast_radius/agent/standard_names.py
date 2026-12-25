"""Names that need no definition in a repository, because a language or a browser brings them along.

"Use `Math.trunc` instead" is good advice even if nobody in the repository has called it yet. Most names of this kind
occur in the repository anyway and are found there, so the lists only have to be good, not complete.

Upper and lower case count: ``ROUND_HALF_UP`` comes with Python, a function ``round_half_up`` does not.
"""

from __future__ import annotations

import builtins
import collections
import dataclasses
import datetime
import decimal
import enum
import functools
import io
import itertools
import json
import keyword
import logging
import math
import os
import pathlib
import re
import sqlite3
import sys
import typing
import unittest.mock

_PYTHON: tuple[object, ...] = (
    *(builtins, collections, dataclasses, datetime, decimal, enum, functools, itertools, json, logging, math, os),
    *(pathlib, re, sqlite3, typing, unittest, unittest.mock),
    *(str, bytes, int, float, list, dict, set, datetime.datetime, datetime.timedelta, datetime.timezone),
    *(decimal.Decimal, pathlib.Path, re.Pattern, re.Match, logging.Logger, sqlite3.Connection, sqlite3.Cursor),
    *(io.TextIOWrapper, unittest.TestCase),
)
# Some more, from modules in which most names are too ordinary, such as ``tasks`` or ``sample``.
_PYTHON_PICKED = """
    DictReader DictWriter TaskGroup ZoneInfo asynccontextmanager compare_digest contextmanager create_task fmean gather
    get_running_loop md5 monotonic nullcontext perf_counter randbelow randint sha256 sleep suppress to_thread token_hex
    token_urlsafe uuid4 uuid5 wait_for
"""

_JAVASCRIPT = """
    async await break case catch class const continue debugger default delete do else export extends finally for
    function if implements import in instanceof interface keyof let new null of private protected public readonly
    return static super switch this throw try typeof undefined unknown var void while yield Array ArrayBuffer BigInt
    Boolean Date Error Function Infinity Intl JSON Map Math NaN Number Object Promise Proxy RangeError Reflect RegExp
    Set String Symbol SyntaxError Temporal TypeError Uint8Array WeakMap WeakSet DateTimeFormat NumberFormat PluralRules
    RelativeTimeFormat formatToParts resolvedOptions apply assign bind call catch charAt charCodeAt codePointAt concat
    constructor endsWith entries every fill filter find findIndex findLast flat flatMap forEach freeze from
    fromEntries getDate getDay getFullYear getHours getMinutes getMonth getTime getTimezoneOffset getUTCDate
    getUTCFullYear getUTCMonth hasOwn hasOwnProperty includes indexOf isArray isFinite isInteger isNaN isSafeInteger
    join keys lastIndexOf length localeCompare map match matchAll normalize padEnd padStart parse parseFloat parseInt
    pop prototype push race reduce reduceRight reject repeat replace replaceAll resolve reverse search shift slice
    some sort splice split startsWith stringify substring test then toExponential toFixed toISOString toJSON
    toLocaleDateString toLocaleLowerCase toLocaleString toLocaleTimeString toLocaleUpperCase toLowerCase toPrecision
    toString toUpperCase toUTCString trim trimEnd trimStart unshift valueOf values MAX_SAFE_INTEGER MIN_SAFE_INTEGER
    EPSILON abs cbrt ceil floor log10 log2 max min pow random round sign sqrt trunc NODE_ENV
"""
_FORMAT_OPTIONS = """
    currencyDisplay dateStyle dayPeriod hour12 hourCycle maximumFractionDigits maximumSignificantDigits
    minimumFractionDigits minimumIntegerDigits minimumSignificantDigits roundingIncrement roundingMode roundingPriority
    signDisplay timeStyle timeZone timeZoneName useGrouping
"""
_BROWSER = """
    AbortController AbortSignal Blob CustomEvent DOMParser Document Element Event EventSource EventTarget File
    FileReader FormData HTMLButtonElement HTMLElement HTMLFormElement HTMLInputElement HTMLSelectElement Headers
    IntersectionObserver KeyboardEvent MouseEvent MutationObserver Node PointerEvent ReadableStream Request
    ResizeObserver Response TextDecoder TextEncoder URL URLSearchParams WebSocket Window Worker XMLHttpRequest
    addEventListener alert appendChild ariaLabel body checked children classList className clearInterval clearTimeout
    clientHeight clientWidth clipboard closest console contains cookie createElement currentTarget dataset disabled
    dispatchEvent document fetch focus getAttribute getBoundingClientRect getElementById getItem headers hidden
    history href htmlFor id innerHTML innerText innerWidth key localStorage location matchMedia maxLength message
    method minLength navigator offsetHeight offsetWidth onBlur onChange onClick onClose onFocus onInput onKeyDown
    onKeyUp onMouseEnter onMouseLeave onSubmit ownerDocument parentElement placeholder preventDefault querySelector
    querySelectorAll queueMicrotask readOnly removeAttribute removeChild removeEventListener removeItem
    requestAnimationFrame scrollIntoView scrollTo scrollTop selectionStart sessionStorage setAttribute setInterval
    setItem setTimeout signal state status statusText stopPropagation structuredClone style submit tabIndex target
    textContent title toggleAttribute type value warn window
"""
_REACT = """
    ChangeEvent ComponentProps ErrorBoundary FormEvent Fragment PropsWithChildren ReactElement ReactNode RefObject
    StrictMode Suspense cloneElement createContext createElement createPortal createRoot dangerouslySetInnerHTML
    forwardRef isValidElement lazy memo prop props ref render setState startTransition useCallback useContext
    useDebugValue useDeferredValue useEffect useId useImperativeHandle useLayoutEffect useMemo useReducer useRef
    useState useSyncExternalStore useTransition
"""
_TYPESCRIPT = """
    Awaited Exclude Extract NonNullable Omit Parameters Partial Pick Readonly ReadonlyArray Record Required ReturnType
    any bigint boolean never number object string symbol
"""
_JAVASCRIPT_TESTS = """
    afterAll afterEach beforeAll beforeEach describe expect fireEvent getByLabelText getByRole getByText jest mock
    mockResolvedValue mockReturnValue queryByText screen spyOn toBe toBeCloseTo toBeInTheDocument toBeNull toBeTruthy
    toContain toEqual toHaveBeenCalled toHaveBeenCalledTimes toHaveBeenCalledWith toHaveLength toMatchObject
    toStrictEqual toThrow userEvent vi waitFor
"""
_PYTEST = "approx capsys caplog conftest fixture mark monkeypatch param parametrize pytest raises skipif tmp_path"
_SQL = """
    abs and as autoincrement avg begin between bigint blob boolean cast char check coalesce commit count cross date
    datetime decimal default delete desc distinct double drop except exists explain float foreign from full glob group
    having ifnull iif in index inner insert instr int integer intersect into is join julianday key left length like
    limit lower ltrim max min not null nullif numeric on or order outer over partition pragma primary printf real
    references replace returning round row_number rowid select set strftime substr substring sum table text timestamp
    total trim typeof union unique unixepoch update upper using values varchar view where with
"""
_CSS = "calc clamp hsl hsla minmax opacity repeat rgb rgba rotate scale translate translateX translateY url var"

# In a sentence they look like a class: `the TypeScript interface`.
_PRODUCTS = """
    AngularJS BitBucket CircleCI CloudFlare CouchDB DynamoDB ElasticSearch FastAPI GitHub GitLab GraphQL IntelliJ
    JavaScript JetBrains JsonSchema LangChain LangGraph LibreOffice LinkedIn MariaDB MongoDB MySQL NestJS NumPy OAuth
    OpenAI OpenAPI OpenSSL OpenTelemetry PayPal PostCSS PostgreSQL PostgREST PowerPoint PowerShell PyCharm PyPI PyTest
    PyTorch QuickBooks RabbitMQ ReactJS SciPy SharePoint SQLAlchemy SQLite StackOverflow TailwindCSS TensorFlow
    TypeScript VSCode VueJS WebKit WhatsApp WordPress YouTube iPadOS macOS phpMyAdmin tvOS watchOS PascalCase
    SCREAMING_SNAKE_CASE UPPER_CASE camelCase lower_case snake_case
"""

STANDARD = frozenset(
    [
        *keyword.kwlist,
        *sys.stdlib_module_names,
        *(name for owner in _PYTHON for name in dir(owner)),
        *_PYTHON_PICKED.split(),
        *(_JAVASCRIPT + _FORMAT_OPTIONS + _BROWSER + _REACT + _TYPESCRIPT + _JAVASCRIPT_TESTS).split(),
        *(_PYTEST + _CSS).split(),
        *_SQL.split(),
        *_SQL.upper().split(),
        *_PRODUCTS.split(),
    ]
)

_BROWSER_OBJECTS = "console crypto document history localStorage location navigator performance sessionStorage window"

STANDARD_OWNERS = frozenset(
    [*sys.stdlib_module_names, *(name for name in STANDARD if name[0].isupper()), *_BROWSER_OBJECTS.split()]
)
"""Whatever follows one of these after a dot belongs to it, as in ``Math.fround`` or ``asyncio.create_task``."""

PRODUCT_FILES = frozenset(
    "alpine.js angular.js backbone.js chart.js d3.js day.js ember.js express.js moment.js next.js node.js nuxt.js p5.js"
    " react.js three.js vue.js".split()
)
"""Products that are written like a file."""
