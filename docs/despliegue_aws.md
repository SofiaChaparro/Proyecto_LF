# Despliegue en AWS — lista completa

Estado: los archivos de contenedor existen (`schema_compiler/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`), pero **no se han construido ni probado**: el demonio de Docker no estaba en marcha cuando se escribieron. Lo primero es hacer la prueba local (sección 3).

## 1. Qué se despliega

| Pieza | Qué es | Dónde correrla |
|---|---|---|
| Backend | FastAPI con API REST y WebSocket; compila C y Rust en tiempo de ejecución | Contenedor (ECS Fargate detrás de un balanceador ALB) |
| Frontend | Archivos estáticos de Vue (`npm run build`) | S3 + CloudFront (o el contenedor con nginx) |
| Base de datos | MongoDB Atlas (ya existe) | No se despliega: se permite el acceso desde AWS |

**No usar AWS App Runner para el backend:** no admite WebSocket y el banco de pruebas lo usa (`/ws/tests`, `/ws/validate`). ECS Fargate con ALB sí lo admite. Una EC2 o Lightsail con Docker también sirve y es más barata.

## 2. Antes de tocar AWS

1. **Commitear y unir el trabajo.** El trabajo de XSD está sin commitear en la rama `feat/modo-xsd`. Hacer commit, subirla y unirla a `master` (o desplegar desde esa rama).
2. **Rotar la contraseña de Atlas.** La cadena de conexión se pegó en una conversación; crear un usuario nuevo o cambiar la contraseña y actualizar `schema_compiler/.env`.
3. **Confirmar que `.env` no está en git** (está en `.gitignore`; comprobar con `git ls-files | grep .env`).
4. **Revisar `package-lock.json` del frontend:** `npm install` lo modificó; el Dockerfile usa `npm ci`, que exige que coincida con `package.json`.
5. Carpeta sobrante: `schema_compiler/compiler/.venv` y `compiler/package-lock.json` no deberían estar ahí; el `.dockerignore` los excluye, pero conviene borrarlos.

## 3. Prueba local con Docker (antes de subir nada)

```powershell
docker compose up --build
```

Abrir `http://localhost:8080` (frontend) y `http://localhost:8000/api/health` (debe decir `connected: true`). Comprobar, en modo JSON y en modo XSD: analizar un esquema, validar un payload con C y con Rust, ejecutar el banco de pruebas (usa WebSocket) y descargar el código. Si Rust o C fallan aquí, fallarán en AWS.

## 4. Variables de entorno

| Variable | Dónde | Valor |
|---|---|---|
| `MONGODB_URI` | backend | Cadena de Atlas (guardarla en **Secrets Manager**, no en la imagen) |
| `MONGODB_DB_NAME` | backend | Nombre de la base |
| `CORS_ORIGINS` | backend | Dominio del frontend, por ejemplo `https://app.ejemplo.com` (el valor por defecto `*` no debe quedar en producción) |
| `WEB_CONCURRENCY` | backend | Procesos de uvicorn (2 por defecto) |
| `DPDA_C_CACHE_DIR`, `DPDA_RUST_CACHE_DIR` | backend | Ya fijadas en el Dockerfile |
| `VITE_API_URL` | frontend, **al compilar** | `https://api.ejemplo.com` (con `https`, para que el WebSocket sea `wss`) |

## 5. Pasos en AWS (ruta recomendada: ECS Fargate + S3/CloudFront)

**Red y base de datos**
1. Elegir región y una VPC con subredes públicas (y privadas si se quiere más seguridad).
2. **Atlas → Network Access:** permitir la salida del backend. Con Fargate en subredes públicas la IP cambia; lo estable es poner las tareas en subredes privadas con un **NAT Gateway y una Elastic IP** y permitir esa IP en Atlas. Como alternativa temporal y menos segura: permitir `0.0.0.0/0` solo mientras se prueba.

**Backend**
3. Crear un repositorio en **ECR** (`dpda-backend`), construir la imagen y subirla:
   ```powershell
   aws ecr get-login-password --region <region> | docker login --username AWS --password-stdin <cuenta>.dkr.ecr.<region>.amazonaws.com
   docker build -t dpda-backend ./schema_compiler
   docker tag dpda-backend:latest <cuenta>.dkr.ecr.<region>.amazonaws.com/dpda-backend:latest
   docker push <cuenta>.dkr.ecr.<region>.amazonaws.com/dpda-backend:latest
   ```
4. Guardar `MONGODB_URI` en **Secrets Manager** y dar permiso de lectura al rol de la tarea.
5. Crear un **clúster ECS** y una **definición de tarea Fargate**: 2 vCPU y 4 GB de memoria como mínimo (compilar Rust consume memoria), puerto 8000, variables de la sección 4, secreto `MONGODB_URI`, logs a **CloudWatch**.
6. Crear un **Application Load Balancer** con listener HTTPS (certificado de **ACM**), grupo de destino con comprobación de salud en `/api/health`, y un tiempo de inactividad de 300 s o más (para el WebSocket).
7. Crear el **servicio ECS** (1 a 2 tareas) conectado al ALB, con el grupo de seguridad que solo acepte tráfico del ALB.
8. Registrar un nombre (por ejemplo `api.ejemplo.com`) hacia el ALB en **Route 53**.

**Frontend**
9. Compilar con la URL real:
   ```powershell
   cd frontend; $env:VITE_API_URL="https://api.ejemplo.com"; npm ci; npm run build
   ```
10. Crear un bucket **S3** privado, subir `dist/` y servirlo con **CloudFront** (acceso con OAC, certificado de ACM, página de error 404 → `/index.html` para la aplicación de una sola página).
11. Registrar `app.ejemplo.com` hacia CloudFront y poner ese dominio en `CORS_ORIGINS` del backend.

## 6. Seguridad (pendiente, no existe en el código)

- **Sin autenticación:** cualquiera con la URL puede pedir compilaciones. Mínimo recomendado: **AWS WAF** en el ALB con límite de peticiones por IP, o una clave de API simple.
- **Límites de entrada:** hay límites de payload (64 MiB), de tokens y de tiempo, pero no de tamaño del esquema ni de peticiones concurrentes; conviene fijarlos en el balanceador o en la aplicación.
- **El servidor ejecuta `gcc` y `rustc` sobre código generado a partir de esquemas de usuarios.** Mantener el contenedor sin privilegios (ya lo hace el Dockerfile), sin acceso a internet de salida salvo Atlas, y con sistema de archivos de solo lectura salvo `/var/cache/dpda`.
- **Atlas:** usuario con permisos solo sobre la base del proyecto.

## 7. Operación

- **Alarmas de CloudWatch:** tareas no saludables, CPU y memoria altas, 5xx en el ALB.
- **Caché de compilación:** es efímera; tras cada reinicio la primera validación recompila C y Rust (unos segundos).
- **Despliegue de cambios:** construir imagen nueva, subirla a ECR y forzar un nuevo despliegue del servicio; para el frontend, subir `dist/` y crear una invalidación en CloudFront.
- **Costo aproximado:** Fargate (2 vCPU, 4 GB, 1 tarea), ALB, NAT Gateway, CloudFront y S3. El NAT Gateway y el ALB suelen ser lo más caro; una EC2 única con Docker reduce el costo.

## 8. Lista de verificación final

- [ ] `docker compose up --build` funciona en local (JSON y XSD, C y Rust, banco de pruebas).
- [ ] Trabajo commiteado y unido; contraseña de Atlas rotada.
- [ ] Imagen en ECR; secreto en Secrets Manager.
- [ ] Atlas permite la IP de salida del backend.
- [ ] `https://api.../api/health` devuelve `connected: true`.
- [ ] El frontend carga y llama al API sin errores de CORS.
- [ ] El WebSocket funciona con `wss://` (ejecutar el banco de pruebas).
- [ ] WAF o límite de peticiones activo.
- [ ] Alarmas configuradas.
