{{- define "weave-pulse.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "weave-pulse.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "weave-pulse.componentName" -}}
{{- printf "%s-%s" (include "weave-pulse.fullname" .ctx | trunc 54 | trimSuffix "-") .component -}}
{{- end -}}

{{- define "weave-pulse.labels" -}}
helm.sh/chart: {{ include "weave-pulse.chart" .ctx }}
app.kubernetes.io/name: {{ include "weave-pulse.name" .ctx }}
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/version: {{ .ctx.Chart.AppVersion | quote }}
app.kubernetes.io/part-of: weave
app.kubernetes.io/managed-by: {{ .ctx.Release.Service }}
{{- if .component }}
app.kubernetes.io/component: {{ .component }}
{{- end }}
{{- with .ctx.Values.global.commonLabels }}
{{ toYaml . }}
{{- end }}
{{- end -}}

{{- define "weave-pulse.selectorLabels" -}}
app.kubernetes.io/name: {{ include "weave-pulse.name" .ctx }}
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "weave-pulse.annotations" -}}
{{- $merged := merge (deepCopy (default dict .extra)) (default dict .ctx.Values.global.commonAnnotations) -}}
{{- with $merged }}
{{- toYaml . }}
{{- end }}
{{- end -}}

{{- define "weave-pulse.podAnnotations" -}}
{{- $merged := merge (deepCopy (default dict .extra)) (default dict .ctx.Values.global.podAnnotations) (default dict .ctx.Values.global.commonAnnotations) -}}
{{- with $merged }}
{{- toYaml . }}
{{- end }}
{{- end -}}

{{- define "weave-pulse.servicePodAnnotations" -}}
{{- $own := dict -}}
{{- if .ctx.Values.secrets.create -}}
{{- $_ := set $own "checksum/secrets" (.ctx.Values.secrets.values | toJson | sha256sum) -}}
{{- end -}}
{{- include "weave-pulse.podAnnotations" (dict "ctx" .ctx "extra" (merge $own (default dict .extra))) -}}
{{- end -}}

{{- define "weave-pulse.podLabels" -}}
{{- include "weave-pulse.selectorLabels" (dict "ctx" .ctx "component" .component) }}
{{- with .ctx.Values.global.podLabels }}
{{ toYaml . }}
{{- end }}
{{- with .extra }}
{{ toYaml . }}
{{- end }}
{{- end -}}

{{- define "weave-pulse.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "weave-pulse.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.image" -}}
{{- $registry := .ctx.Values.global.imageRegistry -}}
{{- $repo := required "image.repository darf nicht leer sein" .image.repository -}}
{{- $tag := .image.tag | default .ctx.Chart.AppVersion -}}
{{- if $registry -}}
{{- printf "%s/%s:%s" (trimSuffix "/" $registry) $repo $tag -}}
{{- else -}}
{{- printf "%s:%s" $repo $tag -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.imagePullPolicy" -}}
{{- .image.pullPolicy | default .ctx.Values.global.imagePullPolicy | default "IfNotPresent" -}}
{{- end -}}

{{- define "weave-pulse.imagePullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
{{- toYaml . }}
{{- end }}
{{- end -}}

{{- define "weave-pulse.requireEnvName" -}}
{{- $where := index . 0 -}}
{{- $name := index . 1 -}}
{{- if not (and (kindIs "string" $name) (regexMatch "^[A-Za-z_][A-Za-z0-9_]*$" $name)) -}}
{{- fail (printf "%s: ein Variablenname ist ungueltig (erlaubt: A-Z, a-z, 0-9, _; nicht mit Ziffer beginnend). Der Name wird nicht ausgegeben." $where) -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- include "weave-pulse.componentName" (dict "ctx" . "component" "secrets") -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.cnpgClusterName" -}}
{{- printf "%s-pg" (include "weave-pulse.fullname" . | trunc 47 | trimSuffix "-") -}}
{{- end -}}

{{- define "weave-pulse.cnpgObjectStoreName" -}}
{{- .Values.postgresql.cnpg.barmanCloudPlugin.objectStoreName | default (include "weave-pulse.cnpgClusterName" .) -}}
{{- end -}}

{{- define "weave-pulse.cnpgRecoveryEnabled" -}}
{{- $r := .Values.postgresql.cnpg.bootstrap.recovery | default dict -}}
{{- if or $r.objectStoreName $r.serverName $r.targetTime -}}true{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresHost" -}}
{{- $mode := .Values.postgresql.mode -}}
{{- if eq $mode "cnpg" -}}
{{- printf "%s-rw" (include "weave-pulse.cnpgClusterName" .) -}}
{{- else if eq $mode "external" -}}
{{- if not .Values.postgresql.external.host -}}
{{- fail "postgresql.mode=external, aber postgresql.external.host ist leer. Ohne Host weiss kein Dienst, wohin er verbinden soll." -}}
{{- end -}}
{{- .Values.postgresql.external.host -}}
{{- else -}}
{{- include "weave-pulse.componentName" (dict "ctx" . "component" "postgres") -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresPort" -}}
{{- if eq .Values.postgresql.mode "external" -}}
{{- .Values.postgresql.external.port | default 5432 -}}
{{- else -}}
5432
{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresSslMode" -}}
{{- if eq .Values.postgresql.mode "external" -}}
{{- $mode := .Values.postgresql.external.sslMode | default "verify-full" -}}
{{- if not (has $mode (list "verify-full" "require")) -}}
{{- fail "postgresql.external.sslMode: erlaubt sind verify-full (Vorgabe) und require. Eine unverschluesselte Verbindung zu einem fremden Server bietet dieses Chart nicht an." -}}
{{- end -}}
{{- $mode -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresSslQuery" -}}
{{- $mode := include "weave-pulse.postgresSslMode" . -}}
{{- if include "weave-pulse.postgresCaEnabled" . -}}?sslmode={{ $mode }}&sslrootcert={{ include "weave-pulse.postgresCaFile" . }}
{{- else if eq $mode "verify-full" -}}?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt
{{- else if $mode -}}?sslmode={{ $mode }}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresCaEnabled" -}}
{{- $ca := .Values.postgresql.external.caSecret | default dict -}}
{{- if and (eq .Values.postgresql.mode "external") $ca.name -}}true{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresCaFile" -}}/etc/weave-pulse/pg-ca/ca.crt{{- end -}}

{{- define "weave-pulse.postgresCaVolumeMount" -}}
{{- if include "weave-pulse.postgresCaEnabled" . -}}
- name: pg-ca
  mountPath: /etc/weave-pulse/pg-ca
  readOnly: true
{{- end -}}
{{- end -}}

{{- define "weave-pulse.postgresCaVolume" -}}
{{- if include "weave-pulse.postgresCaEnabled" . -}}
- name: pg-ca
  secret:
    secretName: {{ .Values.postgresql.external.caSecret.name | quote }}
    items:
      - key: {{ .Values.postgresql.external.caSecret.key | default "ca.crt" | quote }}
        path: ca.crt
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireIngressHosts" -}}
{{- $ing := get .ctx.Values.ingress .name -}}
{{- if and $ing $ing.enabled -}}
{{- if not $ing.hosts -}}
{{- fail (printf "ingress.%s.enabled=true, aber ingress.%s.hosts ist leer." .name .name) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireDistinctIngressHosts" -}}
{{- $seen := dict -}}
{{- range $key := .keys -}}
{{- $ing := get $.ctx.Values.ingress $key -}}
{{- if and $ing $ing.enabled -}}
{{- range $h := $ing.hosts -}}
{{- $host := lower (toString $h.host) -}}
{{- $other := get $seen $host -}}
{{- if and $other (ne $other $key) -}}
{{- fail (printf "ingress.%s und ingress.%s teilen den Host %q. Cookies gelten je Host (ohne Port und Pfad); jeder oeffentliche Dienst braucht einen eigenen Hostnamen." $other $key $h.host) -}}
{{- end -}}
{{- $_ := set $seen $host $key -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requirePostgresMode" -}}
{{- $mode := .Values.postgresql.mode -}}
{{- if not (has $mode (list "cnpg" "external" "bundled")) -}}
{{- fail "postgresql.mode ist unbekannt. Erlaubt sind cnpg (setzt den CloudNativePG-Operator im Cluster voraus), external (bestehender Server) und bundled (ein Deployment plus PVC, kein HA)." -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireResources" -}}
{{- if .Values.global.requireResources -}}
{{- range $c := include "weave-pulse.resourceChecks" . | fromJsonArray -}}
{{- $r := $c.resources | default dict -}}
{{- $requests := get $r "requests" | default dict -}}
{{- $limits := get $r "limits" | default dict -}}
{{- range $field := list (list "requests.cpu" (get $requests "cpu")) (list "requests.memory" (get $requests "memory")) (list "limits.memory" (get $limits "memory")) -}}
{{- if not (index $field 1) -}}
{{- fail (printf "global.requireResources=true, aber %s.%s ist nicht gesetzt." $c.path (index $field 0)) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.envValue" -}}
{{- if kindIs "map" . -}}
{{- toJson . -}}
{{- else if and (kindIs "float64" .) (eq (floor .) .) -}}
{{- printf "%.0f" . -}}
{{- else -}}
{{- toString . -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.reservedNames" -}}
- PULSE_DATABASE_URL
- PULSE_DB_POOL_SIZE
- PULSE_DB_MAX_OVERFLOW
- PULSE_POSTGRES_PASSWORD
- PULSE_SECRET_KEY
- PULSE_UI_SESSION_SECRET
- PULSE_API_BASE_URL
- PULSE_WEAVE_TARGETS
- PULSE_VERSION
- RUN_ALEMBIC_ON_STARTUP
{{- end -}}

{{- define "weave-pulse.env" -}}
{{- $where := printf "config.%s" .service -}}
{{- $config := get .ctx.Values.config .service | default dict -}}
{{- $reserved := include "weave-pulse.reservedNames" .ctx | fromYamlArray -}}
{{- $out := dict -}}
{{- range $var, $val := $config -}}
{{- include "weave-pulse.requireEnvName" (list $where $var) -}}
{{- if has $var $reserved -}}
{{- fail (printf "%s.%s ist reserviert: das Chart setzt diese Variable selbst." $where $var) -}}
{{- end -}}
{{- if not (kindIs "invalid" $val) -}}
{{- $_ := set $out $var (include "weave-pulse.envValue" $val | replace "$" "$$") -}}
{{- end -}}
{{- end -}}
{{- range $var, $val := (default dict .overrides) -}}
{{- $_ := set $out $var $val -}}
{{- end -}}
{{- $lines := list -}}
{{- range $var := (keys $out | sortAlpha) -}}
{{- $lines = append $lines (printf "- name: %s\n  value: %s" $var (get $out $var | quote)) -}}
{{- end -}}
{{- join "\n" $lines -}}
{{- end -}}

{{- define "weave-pulse.targetsJson" -}}
{{- $out := dict -}}
{{- range $name, $target := (.Values.weaveTargets | default dict) -}}
{{- if not (kindIs "map" $target) -}}
{{- fail (printf "weaveTargets.%s ist keine Abbildung." $name) -}}
{{- end -}}
{{- $entry := dict -}}
{{- range $key, $val := $target -}}
{{- if not (kindIs "invalid" $val) -}}
{{- $_ := set $entry $key (ternary $val (include "weave-pulse.envValue" $val) (kindIs "bool" $val)) -}}
{{- end -}}
{{- end -}}
{{- $_ := set $out $name $entry -}}
{{- end -}}
{{- toJson $out | replace "$" "$$" -}}
{{- end -}}

{{- define "weave-pulse.targetTokenNames" -}}
{{- $reserved := include "weave-pulse.reservedNames" . | fromYamlArray -}}
{{- $names := list -}}
{{- range $name, $target := (.Values.weaveTargets | default dict) -}}
{{- $where := printf "weaveTargets.%s" $name -}}
{{- if not (kindIs "map" $target) -}}
{{- fail (printf "%s ist keine Abbildung." $where) -}}
{{- end -}}
{{- range $key := list "tenant_id" "base_url" "token_env" -}}
{{- if not (get $target $key) -}}
{{- fail (printf "%s.%s fehlt." $where $key) -}}
{{- end -}}
{{- end -}}
{{- include "weave-pulse.requireEnvName" (list (printf "%s.token_env" $where) $target.token_env) -}}
{{- if or (has $target.token_env $reserved) (hasKey ($.Values.config.pulse | default dict) $target.token_env) -}}
{{- fail (printf "%s.token_env verweist auf eine Variable, die das Chart schon anders belegt." $where) -}}
{{- end -}}
{{- $names = append $names $target.token_env -}}
{{- end -}}
{{- toYaml ($names | uniq | sortAlpha) -}}
{{- end -}}

{{- define "weave-pulse.secretRef" -}}
- name: {{ .name }}
  valueFrom:
    secretKeyRef:
      name: {{ .secret | quote }}
      key: {{ .key | default .name | quote }}
      {{- if .optional }}
      optional: true
      {{- end }}
{{- end -}}

{{- define "weave-pulse.postgresPasswordEnv" -}}
{{- if eq .ctx.Values.postgresql.mode "cnpg" -}}
{{- $secret := .ctx.Values.postgresql.cnpg.bootstrap.initdb.secret.name | default (printf "%s-app" (include "weave-pulse.cnpgClusterName" .ctx)) -}}
{{- include "weave-pulse.secretRef" (dict "name" .name "secret" $secret "key" "password") -}}
{{- else -}}
{{- include "weave-pulse.secretRef" (dict "name" .name "secret" (include "weave-pulse.secretName" .ctx) "key" "PULSE_POSTGRES_PASSWORD") -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.databaseUrl" -}}
{{- printf "postgresql+psycopg://%s:$(PULSE_POSTGRES_PASSWORD)@%s:%v/%s%s" .Values.postgresql.user (include "weave-pulse.postgresHost" .) (include "weave-pulse.postgresPort" .) .Values.postgresql.database (include "weave-pulse.postgresSslQuery" .) -}}
{{- end -}}

{{- define "weave-pulse.backendEnv" -}}
{{- $ctx := .ctx -}}
{{ include "weave-pulse.secretRef" (dict "name" "PULSE_SECRET_KEY" "secret" (include "weave-pulse.secretName" $ctx)) }}
{{ include "weave-pulse.postgresPasswordEnv" (dict "ctx" $ctx "name" "PULSE_POSTGRES_PASSWORD") }}
{{ include "weave-pulse.env" (dict "ctx" $ctx "service" "pulse" "overrides" (dict
      "PULSE_DATABASE_URL" (include "weave-pulse.databaseUrl" $ctx)
      "PULSE_DB_POOL_SIZE" (toString .workload.dbPool.size)
      "PULSE_DB_MAX_OVERFLOW" (toString .workload.dbPool.maxOverflow)
      "PULSE_WEAVE_TARGETS" (include "weave-pulse.targetsJson" $ctx))) }}
{{- end -}}

{{- define "weave-pulse.apiUrl" -}}
{{- with .Values.internalUrls.api -}}
{{- toString . | replace "$" "$$" -}}
{{- else -}}
{{- if not .Values.api.enabled -}}
{{- fail "frontend.enabled=true mit api.enabled=false braucht internalUrls.api." -}}
{{- end -}}
{{- printf "http://%s:%v" (include "weave-pulse.componentName" (dict "ctx" . "component" "api")) .Values.api.service.port -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requiredSecretNames" -}}
{{- $names := list -}}
{{- if or .Values.api.enabled .Values.worker.enabled -}}
{{- $names = append $names "PULSE_SECRET_KEY" -}}
{{- end -}}
{{- if .Values.frontend.enabled -}}
{{- $names = append $names "PULSE_UI_SESSION_SECRET" -}}
{{- end -}}
{{- $backend := or .Values.api.enabled .Values.worker.enabled -}}
{{- if or (eq .Values.postgresql.mode "bundled") (and $backend (eq .Values.postgresql.mode "external")) -}}
{{- $names = append $names "PULSE_POSTGRES_PASSWORD" -}}
{{- end -}}
{{- if .Values.worker.enabled -}}
{{- $names = concat $names (include "weave-pulse.targetTokenNames" . | fromYamlArray) -}}
{{- end -}}
{{- toYaml $names -}}
{{- end -}}

{{- define "weave-pulse.requireSecrets" -}}
{{- $s := .Values.secrets -}}
{{- if and $s.existingSecret $s.create -}}
{{- fail "secrets.existingSecret und secrets.create sind beide gesetzt. Genau eines von beidem angeben." -}}
{{- end -}}
{{- if and (not $s.existingSecret) (not $s.create) -}}
{{- fail (printf "Weder secrets.existingSecret noch secrets.create ist gesetzt. Entweder\n    --set secrets.existingSecret=<name>\n(ein vorhandenes Secret mit den Schluesseln %s), oder\n    --set secrets.create=true --set secrets.values.<NAME>=...\n(die Werte stehen dann im Klartext in der Helm-Release-Historie)." (include "weave-pulse.requiredSecretNames" . | fromYamlArray | join ", ")) -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireDatabaseNames" -}}
{{- $external := eq .Values.postgresql.mode "external" -}}
{{- $pattern := ternary "^[A-Za-z0-9_][A-Za-z0-9._~-]{0,62}$" "^[a-z_][a-z0-9_]{0,62}$" $external -}}
{{- $allowed := ternary "Buchstaben, Ziffern und . _ ~ -" "Kleinbuchstaben, Ziffern und Unterstriche, nicht mit einer Ziffer beginnend" $external -}}
{{- range $key := list "database" "user" -}}
{{- if not (regexMatch $pattern (toString (get $.Values.postgresql $key))) -}}
{{- fail (printf "postgresql.%s: erlaubt sind %s." $key $allowed) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.resourceChecks" -}}
{{- $v := .Values -}}
{{- $checks := list -}}
{{- range $key := list "api" "worker" "frontend" -}}
{{- $c := get $v $key -}}
{{- if $c.enabled -}}
{{- $checks = append $checks (dict "path" (printf "%s.resources" $key) "resources" $c.resources) -}}
{{- end -}}
{{- end -}}
{{- if eq $v.postgresql.mode "bundled" -}}
{{- $checks = append $checks (dict "path" "postgresql.bundled.resources" "resources" $v.postgresql.bundled.resources) -}}
{{- else if eq $v.postgresql.mode "cnpg" -}}
{{- $checks = append $checks (dict "path" "postgresql.cnpg.resources" "resources" $v.postgresql.cnpg.resources) -}}
{{- if $v.postgresql.cnpg.barmanCloudPlugin.enabled -}}
{{- $checks = append $checks (dict "path" "postgresql.cnpg.barmanCloudPlugin.sidecarResources" "resources" $v.postgresql.cnpg.barmanCloudPlugin.sidecarResources) -}}
{{- end -}}
{{- end -}}
{{- toJson $checks -}}
{{- end -}}

{{- define "weave-pulse.requireDbBudget" -}}
{{- $v := .Values -}}
{{- $total := int $v.postgresql.reservedConnections -}}
{{- range $key := list "api" "worker" -}}
{{- $w := get $v $key -}}
{{- if $w.enabled -}}
{{- $auto := get $v.autoscaling $key -}}
{{- $replicas := ternary $auto.maxReplicas $w.replicas $auto.enabled | int -}}
{{- if eq $key "api" -}}
{{- $replicas = add $replicas (div (add $replicas 3) 4) -}}
{{- end -}}
{{- $connections := mul $replicas (add $w.dbPool.size $w.dbPool.maxOverflow) -}}
{{- if and (eq $key "worker") (or $auto.enabled (ne $w.strategyType "Recreate")) -}}
{{- $connections = mul 2 $connections -}}
{{- end -}}
{{- $total = add $total $connections -}}
{{- end -}}
{{- end -}}
{{- if gt $total (int $v.postgresql.maxConnections) -}}
{{- fail (printf "Verbindungsbudget ueberschritten: postgresql.reservedConnections plus maximale Replikenzahl (samt zusaetzlicher Pods beim Rollout) x dbPool (size + maxOverflow) von api und worker ergibt %d, postgresql.maxConnections erlaubt %d." (int $total) (int $v.postgresql.maxConnections)) -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireDrain" -}}
{{- range $key := list "api" "worker" "frontend" -}}
{{- $c := get $.Values $key -}}
{{- $sleep := $c.preStopSleepSeconds | default 0 -}}
{{- range $field, $value := dict "terminationGracePeriodSeconds" $c.terminationGracePeriodSeconds "preStopSleepSeconds" $sleep -}}
{{- if not (regexMatch "^[0-9]{1,9}$" (toString $value)) -}}
{{- fail (printf "%s.%s muss eine ganze Zahl Sekunden sein." $key $field) -}}
{{- end -}}
{{- end -}}
{{- if and (gt (int $sleep) 0) (ge (int $sleep) (int $c.terminationGracePeriodSeconds)) -}}
{{- fail (printf "%s.preStopSleepSeconds muss kleiner als %s.terminationGracePeriodSeconds sein." $key $key) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.preStopSleep" -}}
{{- if gt (int (.preStopSleepSeconds | default 0)) 0 -}}
lifecycle:
  preStop:
    exec:
      command: ["sleep", {{ .preStopSleepSeconds | toString | quote }}]
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requireCnpg" -}}
{{- $cnpg := .Values.postgresql.cnpg -}}
{{- $sync := $cnpg.synchronous -}}
{{- if and $sync (hasKey ($sync | default dict) "number") -}}
{{- $limit := add (int $cnpg.instances) (len (default list $sync.standbyNamesPre)) (len (default list $sync.standbyNamesPost)) -}}
{{- if ge (int $sync.number) (int $limit) -}}
{{- fail "postgresql.cnpg.synchronous.number muss kleiner sein als instances plus standbyNamesPre/Post." -}}
{{- end -}}
{{- end -}}
{{- $p := $cnpg.barmanCloudPlugin -}}
{{- if $p.enabled -}}
{{- if not $p.destinationPath -}}
{{- fail "postgresql.cnpg.barmanCloudPlugin.enabled=true, aber destinationPath ist leer." -}}
{{- end -}}
{{- if and (not $p.inheritFromIAMRole) (not $p.s3CredentialsSecret.name) -}}
{{- fail "postgresql.cnpg.barmanCloudPlugin.enabled=true mit inheritFromIAMRole=false, aber s3CredentialsSecret.name ist leer." -}}
{{- end -}}
{{- if and $p.kmsKeyId (ne $p.encryption "aws:kms") -}}
{{- fail "postgresql.cnpg.barmanCloudPlugin.kmsKeyId wirkt nur mit encryption: aws:kms." -}}
{{- end -}}
{{- end -}}
{{- if include "weave-pulse.cnpgRecoveryEnabled" . -}}
{{- $r := $cnpg.bootstrap.recovery -}}
{{- if not $r.serverName -}}
{{- fail "postgresql.cnpg.bootstrap.recovery ist gesetzt, aber postgresql.cnpg.bootstrap.recovery.serverName ist leer." -}}
{{- end -}}
{{- if and (not $p.enabled) (not $r.objectStoreName) -}}
{{- fail "postgresql.cnpg.bootstrap.recovery.objectStoreName fehlt. Ohne barmanCloudPlugin.enabled=true legt das Chart keinen ObjectStore an." -}}
{{- end -}}
{{- if and $p.enabled $p.archiving (eq (toString $r.serverName) (toString ($p.serverName | default (include "weave-pulse.cnpgClusterName" .)))) -}}
{{- fail "postgresql.cnpg.barmanCloudPlugin.serverName muss sich von postgresql.cnpg.bootstrap.recovery.serverName unterscheiden, sonst archiviert der neue Cluster in die Sicherung, aus der er wiederhergestellt wird." -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.requirePublicUrl" -}}
{{- $url := (.Values.config.frontend | default dict).PULSE_UI_BASE_URL | default "" | toString | trim -}}
{{- if and $url (not (regexMatch "^(?i:https?)://[^/?#\\s]\\S*$" $url)) -}}
{{- fail "config.frontend.PULSE_UI_BASE_URL muss eine vollstaendige Adresse mit http:// oder https:// sein." -}}
{{- end -}}
{{- end -}}

{{- define "weave-pulse.validate" -}}
{{- include "weave-pulse.requirePostgresMode" . -}}
{{- include "weave-pulse.requireDatabaseNames" . -}}
{{- include "weave-pulse.requireSecrets" . -}}
{{- $_ := include "weave-pulse.targetTokenNames" . -}}
{{- include "weave-pulse.requireDbBudget" . -}}
{{- include "weave-pulse.requireDrain" . -}}
{{- include "weave-pulse.requirePublicUrl" . -}}
{{- include "weave-pulse.requireResources" . -}}
{{- end -}}
