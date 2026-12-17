FROM weyai-de-lab-r1-im:local
WORKDIR /app
COPY patches/employee-*.patch /overlay/
COPY enterprise16/build.mjs /overlay/build.mjs
RUN ["node", "/overlay/build.mjs"]
COPY migrations/*.sql /overlay/
COPY enterprise16/*.mjs enterprise16/*.html /app/
HEALTHCHECK --interval=10s --timeout=4s --start-period=30s CMD ["node","-e","fetch('http://127.0.0.1:8080/health').then(r=>process.exit(r.ok?0:1))"]
ENTRYPOINT ["/bin/bash","/launch.sh"]
CMD []
