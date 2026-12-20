# One stage builds the React frontend, one installs what the server needs, and the last one is
# the image: it serves the frontend and the API from one uvicorn process on port 8080.
# Base images are pinned by digest (inherited). Alpine's own packages are the newest of its
# release on the day of the build; /licenses/inventory.tsv says which ones a build got.

# Which version this is, and from which source. The first is a copy of the file VERSION, and a build that is told something
# else fails. The second is a full commit only if nothing differs from it: see "source" in scripts/version.py.
ARG PRODUCT_VERSION=0.1.0-dev.1
ARG SOURCE_REVISION=unknown

FROM node:24-alpine3.24@sha256:f777d4615e9f225aa23d72dc05bd8454a0fadcb033e00417c5b9257f5585677b AS builder
WORKDIR /app
COPY app/frontend/package.json app/frontend/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY app/frontend/ .
# Fonts are bundled from @fontsource packages; nothing is fetched at runtime.
# The notices of the packages that really went into the build are collected on the way.
COPY VERSION /VERSION
ARG PRODUCT_VERSION
ARG SOURCE_REVISION
RUN mkdir /notices && PRODUCT_VERSION="$PRODUCT_VERSION" SOURCE_REVISION="$SOURCE_REVISION" \
    STITCH_IDENTITY=/identity.json STITCH_NOTICES=/notices npm run build

# Alpine keeps the texts of all usual licenses in one package, and the notices of some libraries in others.
FROM python:3.12.16-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS terms
RUN apk add --no-cache spdx-licenses-text libjpeg-turbo-doc libmd-doc libx11-doc libxau-doc sqlite-doc leptonica-doc

# What scripts/third_party.py collected. "--build-context collected=FOLDER" takes another collection, for an image whose
# Alpine packages are newer than the one in the repository.
FROM scratch AS collected
COPY licenses /

FROM python:3.12.16-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS runtime

# poppler-utils renders PDF pages. font-liberation (OFL) stands in for the
# standard PDF fonts: without it, patterns that do not embed Helvetica, Times
# or Courier render as blank pages. font-dejavu (Bitstream Vera licence) has the
# letters and signs of the PDFs that the app itself makes. tzdata has the time zones
# for TZ. .build-deps supports source builds when a
# dependency has no compatible wheel and is removed again below.
RUN apk upgrade --no-cache \
    && apk add --no-cache poppler-utils font-liberation font-dejavu tzdata tesseract-ocr \
    && apk add --no-cache --virtual .build-deps \
    gcc \
    musl-dev \
    zlib-dev \
    jpeg-dev \
    libffi-dev

WORKDIR /app/backend
COPY app/backend/requirements.txt app/backend/requirements.lock ./

# Install runtime libraries explicitly so removing build dependencies preserves them.
# Remove build tooling rather than altering its vulnerability metadata. ensurepip holds another copy of pip.
# reportlab brings sample fonts under assorted terms. The app uses none of them.
RUN apk add --no-cache libjpeg-turbo zlib libffi \
    && pip install --no-cache-dir -r requirements.txt -c requirements.lock \
    && rm -rf /usr/local/lib/python3.12/site-packages/reportlab/fonts /usr/local/lib/python3.12/ensurepip \
    && pip uninstall -y pip setuptools wheel \
    && apk del .build-deps

# Symbol and ZapfDingbats are the two standard PDF fonts that nothing above has:
# check marks, scissors and stars of a pattern would be left out without a word.
# These two come with PDF.js (BSD licence, see LICENSE_FOXIT beside them).
COPY --from=builder /app/node_modules/pdfjs-dist/standard_fonts/FoxitSymbol.pfb \
    /app/node_modules/pdfjs-dist/standard_fonts/FoxitDingbats.pfb \
    /app/node_modules/pdfjs-dist/standard_fonts/LICENSE_FOXIT /usr/share/fonts/foxit/
COPY pdf-symbols.conf /etc/fonts/conf.d/60-pdf-symbols.conf
RUN fc-cache -f

COPY app/backend/ .
COPY --from=builder /app/dist /app/frontend/build
COPY --from=builder /identity.json /app/backend/identity.json
COPY LICENSE /app/LICENSE
COPY entrypoint.sh /entrypoint.sh

# Every notice, and the list of what is in the image.
COPY LICENSE /licenses/LICENSE
RUN --mount=type=bind,from=builder,source=/notices,target=/mnt/npm \
    --mount=type=bind,from=terms,source=/usr/share,target=/mnt/share \
    --mount=type=bind,from=collected,target=/mnt/licenses \
    --mount=type=bind,source=scripts/image_notices.py,target=/mnt/image_notices.py \
    python /mnt/image_notices.py /mnt/npm /mnt/share /mnt/licenses /licenses

# 99:100 is Unraid's nobody:users. A new named volume inherits this ownership;
# a bind mount must be owned by the runtime user before the first start.
RUN chmod 755 /entrypoint.sh \
    && mkdir -p /data \
    && chown 99:100 /data \
    && chmod 750 /data

# One layer with exactly the files that the app has. The older layers of the stage above still
# hold the compiler, pip and outdated packages, and everybody who gets such an image gets those, too.
FROM scratch
COPY --from=runtime / /
ARG PRODUCT_VERSION
ARG SOURCE_REVISION
LABEL org.opencontainers.image.title="Stitch Studio" \
      org.opencontainers.image.version="$PRODUCT_VERSION" \
      org.opencontainers.image.revision="$SOURCE_REVISION" \
      org.opencontainers.image.description="Private crochet studio, based on ZeetLex/knitting-library 86eb5ee58ceaee98a5e48274c916bf1bead776bb. The app is MIT licensed. The image also holds software under other licenses: see /licenses."
ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 TZ=UTC
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 KNITTING_DATA_DIR=/data KNITTING_LOG_DIR=/data/logs
WORKDIR /app/backend
USER 99:100
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"]
ENTRYPOINT ["/entrypoint.sh"]
