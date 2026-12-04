# JDPROTEAM

Aplicación web de gestión de proyectos, equipos, tareas y comunicación interna, desarrollada con Django. Centraliza la planificación, la asignación de responsabilidades, el seguimiento del progreso y la colaboración entre los miembros de cada proyecto.

## Tecnologías

  Componente             Tecnología
  ---------------------- --------------------------------------------------------
  Lenguaje               Python 3.12.7
  Framework              Django 6.0.2
  Base de datos          SQLite
  Interfaz               Django Templates, Tailwind CSS 4.1.16
  Integración CSS        django-tailwind 4.4.2
  Formularios            django-widget-tweaks 1.5.1
  Pruebas                Django TestCase y TransactionTestCase, Coverage 7.18.0
  Control de versiones   Git

## Funcionalidades

-   Registro y autenticación de usuarios.
-   Gestión de proyectos, miembros, roles y asignaciones.
-   Planificación de tareas, prioridades, fechas y horas estimadas y reales.
-   Seguimiento automático del progreso de los proyectos.
-   Conversaciones públicas y privadas, mensajes y confirmaciones de lectura.
-   Dashboards globales e individuales con indicadores de seguimiento.
-   Administración centralizada con restricciones de seguridad.

## Arquitectura

El proyecto sigue la organización modular de Django (Model--Template--View), con servicios de negocio y políticas de autorización centralizadas. Las vistas coordinan las solicitudes HTTP, los formularios validan entradas, los modelos representan los datos y sus restricciones, y los servicios encapsulan operaciones de negocio que requieren consistencia transaccional.

  -----------------------------------------------------------------------------------------------------------------------
  Aplicación                          Responsabilidad
  ----------------------------------- -----------------------------------------------------------------------------------
  `base`                              Configuración general, rutas y plantillas comunes.

  `core`                              Permisos, mixins, administración centralizada, auditoría y pruebas transversales.

  `users`                             Usuarios, autenticación, gestión de cuentas y seguridad de sesiones.

  `roles`                             Catálogo de roles y protección del rol reservado MANAGER.

  `projects`                          Proyectos, gestión de equipos y dashboards.

  `assignments`                       Vinculación de usuarios, proyectos y roles.

  `tasks`                             Tareas, ciclo de vida y recálculo del progreso.

  `messaging`                         Conversaciones, mensajes y confirmaciones de lectura.

  `theme`                             Integración y compilación de Tailwind CSS.
  -----------------------------------------------------------------------------------------------------------------------

## Modelo de datos

  ---------------------------------------------------------------------------------------------------------------------------
  Entidad                             Relaciones y responsabilidad
  ----------------------------------- ---------------------------------------------------------------------------------------
  User                                Cuenta de usuario; los miembros ordinarios se vinculan a su creador.

  Role                                Rol desempeñado dentro de un proyecto.

  Project                             Proyecto asociado a su creador.

  Assignment                          Relaciona un usuario, un proyecto y un rol; una asignación por usuario y proyecto.

  Task                                Pertenece a un proyecto y puede tener un responsable.

  Chat                                Pertenece a un proyecto; las conversaciones privadas tienen participantes explícitos.

  Message                             Mensaje asociado a una conversación y a su autor.

  MessageRead                         Confirmación de lectura de un mensaje por un usuario.
  ---------------------------------------------------------------------------------------------------------------------------

Relaciones principales (esquema conceptual, no sustituye a los modelos ni a las migraciones):

``` mermaid
erDiagram
    USER ||--o{ PROJECT : crea
    USER ||--o{ ASSIGNMENT : recibe
    ROLE ||--o{ ASSIGNMENT : define
    PROJECT ||--o{ ASSIGNMENT : contiene
    PROJECT ||--o{ TASK : contiene
    USER o|--o{ TASK : responsable
    PROJECT ||--o{ CHAT : contiene
    USER }o--o{ CHAT : participa_en_privado
    CHAT ||--o{ MESSAGE : contiene
    USER ||--o{ MESSAGE : escribe
    MESSAGE ||--o{ MESSAGE_READ : registra
    USER ||--o{ MESSAGE_READ : lee
```

## Perfiles y autorización

  ------------------------------------------------------------------------------------------------------------------------------------
  Operación                            Manager                        Member                         Superusuario
  ------------------------------------ ------------------------------ ------------------------------ ---------------------------------
  Consultar proyectos                  Propios                        Asignados                      Global

  Gestionar proyectos y asignaciones   Propios                        No                             Según permisos de la aplicación

  Gestionar miembros                   Propios                        No                             Administración autorizada

  Actualizar progreso de tareas        Proyectos gestionados          Tareas propias accesibles      Según permisos de la aplicación

  Gestionar catálogo de roles          No                             No                             Sí

  Acceder al admin                     No                             No                             Activo y staff

  Consultar chats privados             Solo participante autorizado   Solo participante autorizado   Solo participante autorizado
  ------------------------------------------------------------------------------------------------------------------------------------

El perfil de cuenta y el rol dentro de un proyecto son conceptos distintos. El registro público crea una cuenta Manager; los miembros creados por un Manager quedan sujetos a las asignaciones correspondientes. El rol MANAGER está reservado y protegido.

## Reglas de negocio

-   La creación de un proyecto incorpora la asignación de su propietario como MANAGER y su conversación pública.
-   No se permiten asignaciones duplicadas para un mismo usuario y proyecto ni la modificación ordinaria de la asignación reservada del propietario.
-   Las tareas utilizan los estados `todo`, `in_progress`, `blocked` y `done`.
-   El progreso del proyecto es el porcentaje de tareas completadas; un proyecto sin tareas tiene progreso cero. Las tareas tienen el mismo peso en este cálculo.
-   El progreso se recalcula al crear o eliminar tareas y al cambiar su condición de completada.
-   Los miembros pueden actualizar el estado y las horas reales de sus propias tareas accesibles, no sus campos de planificación.
-   Las horas del proyecto y las horas agregadas de sus tareas son indicadores distintos.
-   La conversación pública pertenece al proyecto; las privadas requieren participación y acceso autorizado al proyecto.
-   No se admiten mensajes vacíos ni confirmaciones de lectura duplicadas o de mensajes propios.

## Seguridad

-   Autenticación y autorización mediante Django, políticas centralizadas y comprobaciones de acceso a objetos.
-   Validación de credenciales vigentes en operaciones sensibles.
-   Protección de los campos de seguridad del usuario y control de transiciones de actividad.
-   Invalidación de sesiones anteriores al desactivar cuentas o cambiar contraseñas; reactivar una cuenta no recupera sesiones invalidadas.
-   Protección CSRF, cookies de sesión HttpOnly, SameSite Lax y configuración de cookies seguras y redirección HTTPS en producción.
-   Contraseñas con longitud mínima de 12 caracteres y validadores configurados.
-   Administración restringida a superusuarios activos con permisos de staff; asignaciones, tareas y mensajería en modo de solo lectura en el admin.
-   La privacidad de conversaciones privadas se aplica también al superusuario.
-   Secretos, bases de datos locales, respaldos y resultados temporales excluidos mediante `.gitignore`.

Estas medidas reducen riesgos, pero no constituyen una certificación de seguridad ni sustituyen la revisión del entorno real de producción.

## Integridad y persistencia

La aplicación combina validaciones de formularios y modelos, restricciones de base de datos y servicios transaccionales. Las operaciones relacionadas se ejecutan de forma atómica para evitar estados parciales. SQLite está configurado con tiempo de espera de 20 segundos y modo de transacción IMMEDIATE. Se han realizado pruebas de concurrencia y recuperación ante fallos; SQLite sigue teniendo limitaciones de escritura concurrente que deben considerarse según la carga real.

## Pruebas y calidad

Se han validado pruebas unitarias, integración, seguridad de sesiones, persistencia, atomicidad y concurrencia. También se han completado las comprobaciones manuales de Manager, Member y Superusuario, navegación, formularios, diseño responsive, accesibilidad básica y estados vacíos.

La cobertura registrada durante la revisión fue del **99,82 %**. Esta cifra corresponde al alcance configurado en `.coveragerc`, que excluye pruebas, migraciones y determinados comandos de gestión; no implica ausencia de defectos. La validación global posterior fue confirmada como satisfactoria, sin aportar aquí su informe numérico completo.

``` powershell
python manage.py test
coverage erase
coverage run manage.py test
coverage report
coverage html
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py audit_integrity
```

El informe HTML se genera en `htmlcov/`.

## Comandos de gestión

  ------------------------------------------------------------------------------------------------------------------------
  Comando                                      Finalidad
  -------------------------------------------- ---------------------------------------------------------------------------
  `python manage.py audit_integrity`           Auditar migraciones, base de datos, restricciones y reglas de integridad.

  `python manage.py seed_demo`                 Generar datos de demostración en desarrollo.

  `python manage.py reset_demo`                Revisar el reinicio de datos de demostración (simulación por defecto).

  `python manage.py tailwind build`            Compilar los estilos.

  `python manage.py collectstatic --noinput`   Recopilar recursos estáticos.
  ------------------------------------------------------------------------------------------------------------------------

Los comandos de demostración no deben utilizarse sobre datos de producción. Consultar `--help` antes de ejecutar operaciones destructivas.

## Estado del proyecto

-   Desarrollo funcional y validaciones técnicas y manuales completados según las comprobaciones realizadas.
-   Dependencias fijadas en `requirements.txt`; `pip check` sin conflictos.
-   Compilación de Tailwind y recopilación de 131 recursos estáticos verificadas.
-   Auditoría de integridad y creación de una copia consistente de SQLite verificadas.
-   Pendientes: documentación de instalación y despliegue, instalación limpia, elección y configuración del alojamiento y servidor de producción, y validación final del despliegue.

## Instalación y despliegue

La guía de instalación y despliegue se incorporará en la siguiente fase. El servidor de desarrollo de Django no debe utilizarse como servidor de producción.
